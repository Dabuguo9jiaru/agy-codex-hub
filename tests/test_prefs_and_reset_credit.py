"""Unit tests for user preferences and official reset-credit tools."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
import uuid

from codex_mcp import CodexAppServerClient
from codex_mcp import tibo_monitor as tibo
from codex_mcp.prefs import (
    DEFAULT_PREFS,
    ACCOUNT_PREF_FIELDS,
    SESSION_PREF_FIELDS,
    adopt_session_override,
    normalize_project_key,
    read_prefs,
    validate_session_key,
    write_prefs,
)


CONSUME_RPC = "account/rateLimitResetCredit/consume"
READ_RPC = "account/rateLimits/read"
NOW = 1_700_000_000


class ClientTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.telemetry_path = self.root / "telemetry.jsonl"
        self.prefs_path = self.root / "codex-mcp-dev-prefs.json"
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(self.telemetry_path),
            "CODEX_PRIMARY_MODEL": "",
            "CODEX_HIGH_COST_MODELS": "",
            "CODEX_ALLOW_API_KEY": "0",
        }))
        self.client = CodexAppServerClient(sys.executable)
        self.addCleanup(self.client.shutdown)
        self.enterContext(mock.patch.object(self.client, "ensure_started"))
        self.rpc = self.enterContext(mock.patch.object(
            self.client, "_request", side_effect=AssertionError("Unexpected RPC")
        ))


class TestPreferences(ClientTestCase):
    def test_quota_exhaustion_policy_global_session_and_legacy_snapshots(self):
        self.prefs_path.write_text(json.dumps({
            "schema_version": 3,
            "session_overrides": {"chat:legacy": {"mode": "manual"}},
        }), encoding="utf-8")
        self.assertEqual(self.client.get_prefs()["quota_exhausted_behavior"], "auto_handback")
        self.assertEqual(self.client.get_prefs("chat:legacy")["quota_exhausted_behavior"], "auto_handback")

        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"})
        self.assertEqual(self.client.get_prefs("chat:new")["quota_exhausted_behavior"], "ask_user")
        self.assertEqual(self.client.get_prefs("chat:legacy")["quota_exhausted_behavior"], "auto_handback")
        self.assertEqual(self.client.get_prefs("chat:legacy")["global_quota_exhausted_behavior"], "ask_user")
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:legacy")
        self.client.set_prefs({"quota_exhausted_behavior": "auto_handback"})
        self.assertEqual(self.client.get_prefs("chat:legacy")["quota_exhausted_behavior"], "ask_user")
        self.assertEqual(self.client.get_prefs("chat:legacy")["global_quota_exhausted_behavior"], "auto_handback")
        self.assertNotIn("global_quota_exhausted_behavior", json.loads(self.prefs_path.read_text(encoding="utf-8")))
        self.assertEqual(self.client.get_prefs("chat:new")["quota_exhausted_behavior"], "auto_handback")
        self.client.set_prefs({"quota_exhausted_behavior": "wait_for_reset"}, session_key="chat:wait")
        self.assertEqual(self.client.get_prefs("chat:wait")["quota_exhausted_behavior"], "wait_for_reset")
        with self.assertRaises(ValueError):
            self.client.set_prefs({"quota_exhausted_behavior": "pause_everything"})

    def test_defaults_merging_and_persistence(self) -> None:
        fields = SESSION_PREF_FIELDS | ACCOUNT_PREF_FIELDS
        defaults = {
            **{key: DEFAULT_PREFS[key] for key in fields},
            "primary_model": "gpt-6.2-sol", "effective_mode": "auto",
            "global_codex_enabled": False,
            "global_quota_exhausted_behavior": "auto_handback",
            "prefs_scope": "global", "session_key": None,
            "has_session_override": False, "session_override_count": 0,
            "session_override_keys": [], "has_policy_override": False,
        }
        self.assertEqual(self.client.get_prefs(), defaults)
        self.assertEqual(read_prefs(self.prefs_path), {
            key: value for key, value in defaults.items()
            if key not in {"primary_model", "effective_mode"}
        })
        self.assertFalse(self.prefs_path.exists())

        self.client.set_prefs({
            "collaboration_intensity": "strict",
            "default_profile": "research_writing",
            "default_autonomy": "autopilot",
            "mode": "manual",
            "manual_model": "gpt-6.2-astra",
            "orchestration_note": "终审前先检查测试",
            "auto_effort_by_stage": {"execute": "max"},
        })
        updated = self.client.set_prefs({
            "auto_effort_by_stage": {"review": "ultra"},
            "reset_credit_policy": {"min_5h_remaining_percent": 100, "max_hours_to_weekly_reset": 0},
        })
        self.assertEqual(updated["collaboration_intensity"], "strict")
        self.assertEqual(updated["default_profile"], "research_writing")
        self.assertEqual(updated["default_autonomy"], "autopilot")
        self.assertEqual(updated["auto_effort_by_stage"], {"plan": "medium", "execute": "max", "review": "ultra"})
        self.assertEqual(updated["reset_credit_policy"], {
            **defaults["reset_credit_policy"], "min_5h_remaining_percent": 100, "max_hours_to_weekly_reset": 0,
        })
        self.assertEqual(updated["primary_model"], "gpt-6.2-astra")
        self.assertEqual(updated["effective_mode"], "manual")
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved, {key: updated[key] for key in fields} | {"schema_version": 4, "session_overrides": {}})
        self.assertEqual(saved["orchestration_note"], "终审前先检查测试")
        new_client = CodexAppServerClient(sys.executable)
        self.addCleanup(new_client.shutdown)
        self.assertEqual(new_client.get_prefs(), updated)
        self.assertEqual(new_client.set_prefs({key: DEFAULT_PREFS[key] for key in SESSION_PREF_FIELDS} | {
            "reset_credit_policy": DEFAULT_PREFS["reset_credit_policy"],
        }), defaults)

    def test_sidebar_engine_visibility_global_only_and_hidden_engines(self):
        field = "sidebar_engine_visibility"
        self.assertIn(field, ACCOUNT_PREF_FIELDS)
        self.assertNotIn(field, SESSION_PREF_FIELDS)
        self.assertEqual(self.client.get_prefs()[field], {"mode": "all", "ids": []})
        self.client.set_prefs({"execution_engine": "claude-code", "stage_bindings": {
            "review": {"engine_id": "gemini-cli"},
        }}, session_key="chat:one")
        result = self.client.set_prefs({field: {"ids": ["pi", "codex", "pi"]}})
        self.assertEqual(result[field], {"mode": "all", "ids": ["pi", "codex"]})
        self.client.set_prefs({field: {"mode": "selected", "ids": ["local_cli"]}})
        self.assertEqual(self.client.get_prefs("chat:one")[field]["ids"], ["local_cli"])
        self.client.set_prefs({field: {"ids": []}})
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved[field], {"mode": "selected", "ids": []})
        self.assertNotIn(field, saved["session_overrides"]["chat:one"])
        for key in ("chat:one", "chat:two"):
            self.assertEqual(self.client.get_prefs(key)[field], saved[field])
        prefs = self.client.get_prefs("chat:one")
        self.assertEqual(prefs["execution_engine"], "claude-code")
        self.assertEqual(prefs["stage_bindings"]["review"]["engine_id"], "gemini-cli")
        with self.assertRaisesRegex(ValueError, "globally"):
            self.client.set_prefs({field: {"mode": "all"}}, session_key="chat:one")

    def test_sidebar_engine_visibility_validation(self):
        for value in (None, [], {"unknown": True}, {"mode": "none"}, {"ids": "pi"},
                      {"ids": ["pi"] * 65}, {"ids": [1]}, {"ids": ["a" * 49]}, {"ids": ["Bad"]},
                      {"ids": ["-bad"]}, {"ids": [""]}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.client.set_prefs({"sidebar_engine_visibility": value})
        self.assertFalse(self.prefs_path.exists())

    def test_sidebar_default_view_defaults_to_all(self) -> None:
        self.assertEqual(self.client.get_prefs()["sidebar_default_view"], "all")
        self.assertEqual(self.client.get_prefs(session_key="chat:one")["sidebar_default_view"], "all")

    def test_legacy_preferences_inherit_sidebar_default_view(self) -> None:
        for version in (1, 2, 3):
            with self.subTest(version=version):
                self.prefs_path.write_text(json.dumps({"schema_version": version}), encoding="utf-8")
                self.assertEqual(self.client.get_prefs()["sidebar_default_view"], "all")
                self.assertEqual(self.client.get_prefs(session_key="chat:one")["sidebar_default_view"], "all")

    def test_sidebar_default_view_round_trips_and_applies_to_session_overrides(self) -> None:
        key = "chat:one"
        self.client.set_prefs({"mode": "manual"}, session_key=key)
        for view in ("session", "all"):
            with self.subTest(view=view):
                updated = self.client.set_prefs({"sidebar_default_view": view})
                self.assertEqual(updated["sidebar_default_view"], view)
                saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["sidebar_default_view"], view)
                self.assertNotIn("sidebar_default_view", saved["session_overrides"][key])
                self.assertEqual(self.client.get_prefs()["sidebar_default_view"], view)
                self.assertEqual(self.client.get_prefs(session_key=key)["sidebar_default_view"], view)

    def test_proactive_switch_is_an_independent_global_opt_in(self) -> None:
        field = "account_proactive_earliest_reset"
        for version in (1, 2, 3, 4):
            self.prefs_path.write_text(json.dumps({"schema_version": version}), encoding="utf-8")
            self.assertIs(self.client.get_prefs()[field], False)
        for version in (2, 3, 4):
            for enabled in (False, True):
                with self.subTest(version=version, enabled=enabled):
                    prefs = {"schema_version": version, "account_rotation_enabled": enabled, field: not enabled}
                    self.prefs_path.write_text(json.dumps(prefs), encoding="utf-8")
                    self.assertIs(read_prefs(self.prefs_path, session_key="chat:one")[field], not enabled)
                    self.client.set_prefs({field: enabled})
                    updated = self.client.set_prefs({"account_rotation_enabled": not enabled})
                    self.assertIs(updated[field], enabled)
                    saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
                    self.assertIs(saved[field], enabled)
        self.client.set_prefs({"account_rotation_enabled": True, field: False})
        with self.assertRaisesRegex(ValueError, "globally"):
            self.client.set_prefs({field: True}, session_key="chat:one")
        with self.assertRaises(ValueError):
            self.client.set_prefs({field: 1})
        self.assertIs(self.client.get_prefs()[field], False)

    def test_v1_preferences_migrate_in_memory_and_are_saved_as_v3(self) -> None:
        for version, tiers, expected in (
            ({}, {
                "simple_task": "low", "medium_task": "medium", "complex_task": "xhigh",
                "medium_review": "low", "complex_review": "max",
            }, {"plan": "low", "execute": "xhigh", "review": "max"}),
            ({"schema_version": 1}, {
                "medium_task": "xhigh", "simple_task": "low", "medium_review": "high",
            }, {"plan": "high", "execute": "xhigh", "review": "high"}),
            ({}, {"simple_task": "low"}, {"plan": "medium", "execute": "low", "review": "medium"}),
            ({"schema_version": 1}, {}, DEFAULT_PREFS["auto_effort_by_stage"]),
        ):
            with self.subTest(version=version, tiers=tiers):
                legacy = {
                    **version, "auto_effort_by_tier": tiers, "auto_primary_model": "legacy-sol",
                    "reset_credit_policy": {"min_reset_credits_reserve": 3},
                }
                original = json.dumps(legacy)
                self.prefs_path.write_text(original, encoding="utf-8")
                prefs = read_prefs(self.prefs_path)
                self.assertIs(prefs["codex_enabled"], False)
                self.assertEqual(prefs["session_override_count"], 0)
                self.assertEqual(prefs["auto_effort_by_stage"], expected)
                self.assertEqual(prefs["auto_primary_model"], "legacy-sol")
                self.assertEqual(prefs["reset_credit_policy"]["min_reset_credits_reserve"], 3)
                self.assertNotIn("auto_effort_by_tier", prefs)
                self.assertEqual(self.prefs_path.read_text(encoding="utf-8"), original)

                write_prefs(self.prefs_path, {"orchestration_note": "Save changes"})
                saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["schema_version"], 4)
                self.assertEqual(saved["auto_effort_by_stage"], expected)
                self.assertNotIn("auto_effort_by_tier", saved)

        self.prefs_path.write_text('{"mode": "manual"}', encoding="utf-8")
        prefs = read_prefs(self.prefs_path)
        self.assertEqual(prefs["mode"], "manual")
        self.assertEqual(prefs["auto_effort_by_stage"], DEFAULT_PREFS["auto_effort_by_stage"])

    def test_v2_project_overrides_are_preserved_without_affecting_session_resolution(self) -> None:
        legacy_projects = {
            "legacy-session": {"mode": "manual", "auto_effort_by_stage": {"execute": "low"}},
            str(self.root): {"orchestration_note": "Project instructions"},
        }
        original = json.dumps({
            "schema_version": 2, "auto_primary_model": "global-sol", "project_overrides": legacy_projects,
        })
        self.prefs_path.write_text(original, encoding="utf-8")
        prefs = read_prefs(self.prefs_path, session_key="legacy-session")
        self.assertIs(prefs["codex_enabled"], False)
        self.assertEqual(prefs["session_override_count"], 0)
        self.assertNotIn("session_overrides", prefs)
        self.assertNotIn("project_overrides", prefs)
        self.assertEqual(prefs["prefs_scope"], "global")
        self.assertEqual(prefs["mode"], "auto")
        self.assertEqual(prefs["auto_primary_model"], "global-sol")
        self.assertEqual(prefs["auto_effort_by_stage"]["execute"], "high")
        self.assertEqual(self.prefs_path.read_text(encoding="utf-8"), original)

        self.client.set_prefs({"codex_enabled": False}, session_key="legacy-session")
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["schema_version"], 4)
        self.assertEqual(saved["project_overrides"], legacy_projects)
        self.assertEqual(saved["session_overrides"]["legacy-session"], {"codex_enabled": False})
        self.assertNotIn("project_overrides", self.client.get_prefs("legacy-session"))

    def test_invalid_disk_schemas_fail_closed(self) -> None:
        for document in (
            {"auto_effort_by_tier": {}, "auto_effort_by_stage": {}},
            {"schema_version": 2, "auto_effort_by_tier": {}, "auto_effort_by_stage": {}},
            {"schema_version": 2, "auto_effort_by_tier": {}},
            {"schema_version": 3, "auto_effort_by_tier": {}, "auto_effort_by_stage": {}},
            {"schema_version": 5},
            {"schema_version": 4, "delegation_strategy": "balanced"},
            {"schema_version": True},
            {"schema_version": 2.0},
            {"schema_version": None},
            {"auto_effort_by_tier": {"medium_review": "invalid"}},
            {"schema_version": 1, "auto_effort_by_tier": {"unknown": "high"}},
            {"schema_version": 1, "sidebar_default_view": "session"},
            {"schema_version": 2, "project_overrides": []},
            {"schema_version": 2, "project_overrides": {"project": {"auto_check_update": True}}},
            {"schema_version": 3, "session_overrides": []},
            {"schema_version": 3, "session_overrides": {"bad/key": {}}},
            {"schema_version": 3, "session_overrides": {"session-1": {"codex_enabled": 0}}},
            {"schema_version": 3, "session_overrides": {"session-1": {"auto_check_update": True}}},
            {"schema_version": 3, "session_overrides": {"session-1": {"sidebar_default_view": "session"}}},
            {"schema_version": 3, "sidebar_default_view": "unknown"},
            {"schema_version": 3, "session_overrides": {"session-1": {}, " session-1 ": {}}},
        ):
            with self.subTest(document=document):
                original = json.dumps(document)
                self.prefs_path.write_text(original, encoding="utf-8")
                with self.assertRaises(ValueError):
                    read_prefs(self.prefs_path)
                with self.assertRaises(ValueError):
                    write_prefs(self.prefs_path, {"orchestration_note": "Keep original"})
                self.assertEqual(self.prefs_path.read_text(encoding="utf-8"), original)

    def test_invalid_updates_do_not_change_saved_preferences(self) -> None:
        self.client.set_prefs({"orchestration_note": "Keep this"})
        original = self.prefs_path.read_bytes()
        for updates in (
            [],
            {"unknown": True},
            {"mode": "automatic"},
            {"sidebar_default_view": "unknown"},
            {"sidebar_default_view": True},
            {"delegation_strategy": "unknown"},
            {"manual_model": 42},
            {"manual_reasoning_effort": "extreme"},
            {"auto_primary_model": False},
            {"auto_review_model": None},
            {"orchestration_note": []},
            {"block_high_cost_models": 1},
            {"codex_enabled": 0},
            {"codex_enabled": "false"},
            {"auto_effort_by_tier": {"complex_review": "high"}},
            {"auto_effort_by_stage": []},
            {"auto_effort_by_stage": {"review": "minimal"}},
            {"auto_effort_by_stage": {"unknown": "high"}},
            {"schema_version": 2},
            {"project_overrides": {}},
            {"session_overrides": {}},
            {"reset_credit_policy": {"allow_model_auto_use": "true"}},
            {"reset_credit_policy": {"min_5h_remaining_percent": -1}},
            {"reset_credit_policy": {"min_weekly_remaining_percent": 101}},
            {"reset_credit_policy": {"min_5h_remaining_percent": True}},
            {"reset_credit_policy": {"max_hours_to_weekly_reset": -0.1}},
            {"reset_credit_policy": {"max_hours_to_weekly_reset": float("inf")}},
            {"reset_credit_policy": {"min_weekly_remaining_percent": float("nan")}},
            {"reset_credit_policy": {"min_reset_credits_reserve": -1}},
            {"reset_credit_policy": {"min_reset_credits_reserve": 1.5}},
        ):
            with self.subTest(updates=updates):
                with self.assertRaises(ValueError):
                    self.client.set_prefs(updates)
                self.assertEqual(self.prefs_path.read_bytes(), original)

    def test_failed_atomic_replacement_preserves_saved_preferences(self) -> None:
        self.client.set_prefs({"mode": "manual"})
        with mock.patch("codex_mcp.prefs.os.replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                self.client.set_prefs({"mode": "auto"})
            with self.assertRaisesRegex(OSError, "replace failed"):
                self.client.set_prefs({"mode": "auto"}, session_key="chat:one")
        self.assertEqual(self.client.get_prefs()["mode"], "manual")
        self.assertFalse(self.client.get_prefs("chat:one")["has_session_override"])
        self.assertEqual(set(self.root.glob("codex-mcp-dev-prefs.json*")), {self.prefs_path})

    def test_prefs_lock_uses_one_temp_file_for_canonical_path_outside_repo(self) -> None:
        repo = self.root / "repo"
        lock_dir = self.root / "locks"
        lock_dir.mkdir()
        (repo / "nested").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        path = repo / "prefs.json"
        canonical_path = os.path.normcase(str(path.resolve()))
        digest = sha256(os.fsencode(canonical_path)).hexdigest()[:16]
        with mock.patch("codex_mcp.prefs.tempfile.gettempdir", return_value=str(lock_dir)):
            write_prefs(path, {"codex_enabled": False})
            self.assertFalse(read_prefs(repo / "nested" / ".." / "prefs.json")["codex_enabled"])
        self.assertEqual(list(lock_dir.iterdir()), [lock_dir / f"codex-mcp-prefs-{digest}.lock"])
        self.assertEqual(list(repo.rglob("*.lock")), [])

    def test_dashboard_edits_thaw_full_snapshots_and_preserve_sparse_writes(self) -> None:
        snapshot = {k: DEFAULT_PREFS[k] for k in SESSION_PREF_FIELDS if k != "stage_bindings"}
        self.assertEqual(len(snapshot), 18)
        snapshot["auto_effort_by_stage"] = {**snapshot["auto_effort_by_stage"], "review": "max"}
        snapshot["quota_elasticity"] = {"enabled": True, "mode": "balanced"}
        self.prefs_path.write_text(json.dumps({
            "schema_version": 4, "session_overrides": {"chat:legacy": snapshot},
        }), encoding="utf-8")
        self.client.set_prefs({"codex_enabled": False}, session_key="chat:legacy")
        toggle = self.client.set_prefs({"codex_enabled": True}, session_key="chat:toggle")
        self.assertEqual(toggle["session_override_keys"], ["codex_enabled"])
        self.assertFalse(toggle["has_policy_override"])
        self.client.set_prefs({"default_profile": "auto"}, session_key="chat:pinned")

        self.client.set_prefs({
            "codex_enabled": True, "default_profile": "research_writing",
            "stage_bindings": {"plan": {"engine_id": "claude-code"}},
            "auto_effort_by_stage": {"plan": "high"}, "quota_elasticity": {"mode": "aggressive"},
            "quota_exhausted_behavior": "ask_user",
        })
        for key in ("chat:toggle", "chat:legacy"):
            prefs = self.client.get_prefs(key)
            self.assertIs(prefs["codex_enabled"], key == "chat:toggle")
            self.assertEqual(prefs["default_profile"], "research_writing")
            self.assertEqual(prefs["stage_bindings"], {"plan": {"engine_id": "claude-code"}})
            self.assertEqual(prefs["quota_exhausted_behavior"], "ask_user")
            self.assertEqual(prefs["auto_effort_by_stage"]["plan"], "high")
            self.assertEqual(prefs["quota_elasticity"]["mode"], "aggressive")
        self.assertEqual(self.client.get_prefs("chat:pinned")["default_profile"], "auto")
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["session_overrides"]["chat:toggle"], {"codex_enabled": True})
        self.assertEqual(saved["session_overrides"]["chat:legacy"], {
            "codex_enabled": False, "auto_effort_by_stage": {"review": "max"},
            "quota_elasticity": {"enabled": True},
        })

    def test_stage_bindings_atomic_overlay_and_clear(self):
        c = self.client
        bindings = dict(plan=dict(engine_id="claude-code", model="opus", reasoning_effort="max"),
                        execute=dict(engine_id="codex", model="gpt-own"))
        c.set_prefs({"stage_bindings": bindings})
        key = "chat:stages"
        session = c.set_prefs({"stage_bindings": {"plan": {"engine_id": "pi"}}}, session_key=key)
        self.assertEqual(session["stage_bindings"], {**bindings, "plan": {"engine_id": "pi"}})
        self.assertEqual(session["session_override_keys"], ["stage_bindings"])
        self.assertTrue(session["has_policy_override"])
        c.set_prefs({"stage_bindings": {"review": {"model": "a"}, "plan": None}}, session_key=key)
        self.assertEqual(c.get_prefs(key)["stage_bindings"], {**bindings, "review": {"model": "a"}})
        c.set_prefs({"stage_bindings": {"review": {"engine_id": "opencode"}}}, session_key=key)
        self.assertEqual(c.get_prefs(key)["stage_bindings"]["review"], {"engine_id": "opencode"})
        session = c.set_prefs({"stage_bindings": {}}, session_key=key)
        self.assertEqual(session["stage_bindings"], bindings)
        self.assertFalse(session["has_policy_override"])
        self.assertEqual(session["session_override_keys"], [])
        c.set_prefs({"stage_bindings": {"execute": {"engine_id": "opencode"}, "plan": None}})
        self.assertEqual(c.get_prefs(key)["stage_bindings"], {"execute": {"engine_id": "opencode"}})
        self.assertEqual(c.set_prefs({"stage_bindings": {}})["stage_bindings"], {})
        c.set_prefs({"stage_bindings": {"plan": {}}, "codex_enabled": True}, session_key=key)
        session = c.set_prefs({"stage_bindings": {"plan": None}}, session_key=key)
        self.assertEqual(session["session_override_keys"], ["codex_enabled"])
        self.assertFalse(session["has_policy_override"])

    def test_stage_bindings_validation(self):
        for entry in ({"engine_id": "Bad"}, {"engine_id": "a" * 49}, {"model": "a" * 161},
                      {"model": "a\0"}, {"model": None}, {"reasoning_effort": "huge"}, {"bad": ""}, []):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                self.client.set_prefs({"stage_bindings": {"plan": entry}})
        with self.assertRaises(ValueError):
            self.client.set_prefs({"stage_bindings": {"design": None}})
        valid = {"plan": {"engine_id": "", "model": "a" * 160, "reasoning_effort": ""}}
        self.assertEqual(self.client.set_prefs({"stage_bindings": valid})["stage_bindings"], valid)

    def test_session_follows_global_except_explicit_fields_until_reset(self) -> None:
        key, other = "chat:one", "chat:two"
        initial = self.client.get_prefs(f" {key} ")
        self.assertIs(initial["codex_enabled"], False)
        self.assertEqual(initial["session_key"], key)
        self.assertEqual(initial["prefs_scope"], "global")
        self.assertEqual(self.client.set_prefs({}, session_key=key), initial)
        self.assertFalse(self.prefs_path.exists())

        global_updates = {
            "codex_enabled": False,
            "collaboration_intensity": "strict",
            "auto_primary_model": "global-sol",
            "auto_review_model": "global-review",
            "auto_effort_by_stage": {"plan": "high", "execute": "max"},
            "block_high_cost_models": True,
            "orchestration_note": "Global guidance",
            "auto_check_update": True,
            "reset_credit_policy": {"min_reset_credits_reserve": 2},
        }
        global_prefs = self.client.set_prefs(global_updates)
        following = self.client.get_prefs(key)
        self.assertIs(following["codex_enabled"], False)
        self.assertFalse(following["has_session_override"])
        self.assertEqual(following["auto_primary_model"], "global-sol")

        self.client.set_prefs({"mode": "manual"}, session_key=other)
        patch = {
            "codex_enabled": True,
            "collaboration_intensity": "standard",
            "auto_effort_by_stage": {"plan": "low"},
            "auto_review_model": "",
            "block_high_cost_models": False,
            "orchestration_note": "",
        }
        self.client.set_prefs(patch, session_key=f" {key} ")
        effective = self.client.set_prefs({"auto_effort_by_stage": {"review": "xhigh"}}, session_key=key)
        self.assertEqual(effective, self.client.get_prefs(key))
        self.assertEqual(effective["prefs_scope"], "session")
        self.assertEqual(effective["session_key"], key)
        self.assertTrue(effective["has_session_override"])
        self.assertTrue(effective["has_policy_override"])
        self.assertEqual(effective["session_override_keys"], sorted(patch))
        self.assertEqual(effective["session_override_count"], 2)
        self.assertEqual(effective["collaboration_intensity"], "standard")
        self.assertEqual(effective["auto_primary_model"], "global-sol")
        self.assertEqual(effective["auto_review_model"], "")
        self.assertFalse(effective["block_high_cost_models"])
        self.assertEqual(effective["orchestration_note"], "")
        self.assertEqual(effective["auto_effort_by_stage"], {"plan": "low", "execute": "max", "review": "xhigh"})
        self.assertEqual(effective["reset_credit_policy"], global_prefs["reset_credit_policy"])
        self.assertTrue(effective["auto_check_update"])
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["session_overrides"], {
            key: {**patch, "auto_effort_by_stage": {"plan": "low", "review": "xhigh"}},
            other: {"mode": "manual"},
        })

        self.client.set_prefs({
            "auto_primary_model": "later-sol", "auto_effort_by_stage": {"plan": "ultra", "execute": "high"},
            "auto_check_update": False, "reset_credit_policy": {"min_reset_credits_reserve": 3},
        })
        changed_global = self.client.get_prefs("chat:new")
        self.assertIs(changed_global["codex_enabled"], False)
        self.assertEqual(changed_global["auto_primary_model"], "later-sol")
        session = self.client.get_prefs(key)
        expected = {**effective, "auto_primary_model": "later-sol",
                    "auto_effort_by_stage": {"plan": "low", "execute": "high", "review": "xhigh"}}
        for field in SESSION_PREF_FIELDS:
            self.assertEqual(session[field], expected[field], field)
        self.assertFalse(session["auto_check_update"])
        self.assertEqual(session["reset_credit_policy"]["min_reset_credits_reserve"], 3)
        self.client.set_prefs({"codex_enabled": True})
        self.assertIs(self.client.get_prefs(other)["codex_enabled"], True)
        self.client.set_prefs({"codex_enabled": False})
        reset = self.client.set_prefs({}, session_key=key, reset_session_override=True)
        self.assertEqual(reset, self.client.set_prefs({}, session_key=key, reset_session_override=True))
        self.assertEqual(reset, self.client.get_prefs(key))
        self.assertEqual(reset["prefs_scope"], "global")
        self.assertFalse(reset["has_session_override"])
        self.assertEqual(reset["session_key"], key)
        self.assertEqual(reset["session_override_count"], 1)
        global_prefs = self.client.get_prefs()
        for field in SESSION_PREF_FIELDS:
            self.assertEqual(reset[field], global_prefs[field], field)
        self.client.set_prefs({"codex_enabled": True})
        self.assertIs(self.client.get_prefs(key)["codex_enabled"], True)
        self.assertEqual(self.client.get_prefs(other)["mode"], "manual")

    def test_session_rejects_account_fields_and_invalid_reset_requests(self) -> None:
        self.client.set_prefs({"mode": "manual"}, session_key="chat:one")
        original = self.prefs_path.read_bytes()
        for updates, controls in (
            ({"auto_check_update": False}, {"session_key": "chat:one"}),
            ({"dismissed_update_version": "v2.9.5"}, {"session_key": "chat:one"}),
            ({"sidebar_default_view": "session"}, {"session_key": "chat:one"}),
            ({"reset_credit_policy": {}}, {"session_key": "chat:one"}),
            ({}, {"reset_session_override": True}),
            ({"mode": "auto"}, {"session_key": "chat:one", "reset_session_override": True}),
            ({}, {"session_key": "chat:one", "reset_session_override": 1}),
            ({"codex_enabled": False}, {"session_key": "bad/key"}),
        ):
            with self.subTest(updates=updates, controls=controls):
                with self.assertRaises(ValueError):
                    self.client.set_prefs(updates, **controls)
                self.assertEqual(self.prefs_path.read_bytes(), original)

    def test_adopt_toggle_wins_and_preserves_permanent_policy(self) -> None:
        self.client.set_prefs({"codex_enabled": False, "orchestration_note": "KeepMe"}, session_key="chat:existing")
        self.client.set_prefs({"codex_enabled": True}, session_key="conv-toggle")
        result = self.client.adopt_session_override("conv-toggle", "chat:existing")
        self.assertTrue(result["codex_enabled"])
        self.assertEqual(result["orchestration_note"], "KeepMe")
        self.assertFalse(self.client.get_prefs("conv-toggle")["has_session_override"])

    def test_adopt_synthetic_auto_temp_preserves_explicit_permanent_disable(self) -> None:
        self.client.set_prefs({"codex_enabled": True})
        self.client.set_prefs({"codex_enabled": False, "orchestration_note": "StayOff"}, session_key="chat:explicit-off")
        self.client.set_prefs({"codex_enabled": True}, session_key="conv-auto-123456")
        existing = self.client.adopt_session_override("conv-auto-123456", "chat:explicit-off")
        self.assertIs(existing["codex_enabled"], False)
        self.assertEqual(existing["orchestration_note"], "StayOff")

        # Adopting onto a brand-new conversation with no override still enables Codex
        self.client.set_prefs({"codex_enabled": True}, session_key="conv-auto-654321")
        fresh = self.client.adopt_session_override("conv-auto-654321", "chat:brand-new")
        self.assertIs(fresh["codex_enabled"], True)

    def test_adopt_legacy_snapshot_merges_only_differences_and_toggle(self) -> None:
        snapshot = {k: DEFAULT_PREFS[k] for k in SESSION_PREF_FIELDS}
        snapshot["auto_effort_by_stage"] = {**snapshot["auto_effort_by_stage"], "review": "max"}
        self.prefs_path.write_text(json.dumps({
            "schema_version": 4,
            "session_overrides": {
                "conv-old": snapshot,
                "chat:target": {"codex_enabled": True, "orchestration_note": "KeepMe",
                                "auto_effort_by_stage": {"plan": "high"}},
            },
        }), encoding="utf-8")
        result = adopt_session_override(self.prefs_path, source_key="conv-old", target_key="chat:target")
        self.assertFalse(result["codex_enabled"])
        self.assertEqual(result["orchestration_note"], "KeepMe")
        self.assertEqual(result["auto_effort_by_stage"], {"plan": "high", "execute": "high", "review": "max"})

    def test_legacy_16_field_snapshot_and_nested_profile_overrides_thaw_cleanly(self) -> None:
        legacy_16 = {k: DEFAULT_PREFS[k] for k in SESSION_PREF_FIELDS if k != "profile_model_overrides"}
        legacy_16["codex_enabled"] = True
        nested_17 = {
            **{k: DEFAULT_PREFS[k] for k in SESSION_PREF_FIELDS},
            "codex_enabled": True,
            "profile_model_overrides": {
                "software_engineering": {"execute_codex_effort": "medium", "review_codex_effort": "max"},
            },
        }
        self.prefs_path.write_text(json.dumps({
            "schema_version": 4,
            "profile_model_overrides": {"software_engineering": {"execute_codex_effort": "medium"}},
            "session_overrides": {
                "chat:legacy16": legacy_16,
                "chat:nested17": nested_17,
                "conv-legacy16": {**legacy_16, "codex_enabled": True},
                "chat:perm": {"codex_enabled": False, "default_autonomy": "copilot"},
            },
        }), encoding="utf-8")

        # Dashboard updates global autonomy + software_engineering execute effort -> both legacy snapshots thaw cleanly.
        self.client.set_prefs({
            "default_autonomy": "autopilot",
            "profile_model_overrides": {"software_engineering": {"execute_codex_effort": "xhigh"}},
        })
        eff16 = self.client.get_prefs("chat:legacy16")
        self.assertTrue(eff16["codex_enabled"])
        self.assertEqual(eff16["default_autonomy"], "autopilot")
        eff17 = self.client.get_prefs("chat:nested17")
        self.assertEqual(eff17["profile_model_overrides"]["software_engineering"]["execute_codex_effort"], "xhigh")
        self.assertEqual(eff17["profile_model_overrides"]["software_engineering"]["review_codex_effort"], "max")

        # Adopting a 16-field legacy conv-* onto chat:perm merges codex_enabled=True without clobbering copilot!
        adopted = adopt_session_override(self.prefs_path, source_key="conv-legacy16", target_key="chat:perm")
        self.assertTrue(adopted["codex_enabled"])
        self.assertEqual(adopted["default_autonomy"], "copilot")

    def test_adopt_16_field_legacy_snapshot_to_fresh_target_thaws_and_enforces_32_profile_limit(self) -> None:
        legacy_16 = {k: DEFAULT_PREFS[k] for k in SESSION_PREF_FIELDS if k != "profile_model_overrides"}
        legacy_16["codex_enabled"] = True
        self.prefs_path.write_text(json.dumps({
            "schema_version": 4,
            "session_overrides": {
                "conv-fresh16": legacy_16,
                "chat:full32": {
                    "codex_enabled": True,
                    "profile_model_overrides": {f"p_{i:02d}": {"execute_codex_effort": "high"} for i in range(32)},
                },
                "conv-extra1": {
                    "profile_model_overrides": {"p_extra": {"execute_codex_effort": "max"}},
                },
            },
        }), encoding="utf-8")

        # Direct adoption onto brand-new permanent target (no prior global write) must thaw to toggle-only!
        fresh = adopt_session_override(self.prefs_path, source_key="conv-fresh16", target_key="chat:brandnew")
        self.assertTrue(fresh["codex_enabled"])
        self.assertFalse(fresh["has_policy_override"])
        self.assertEqual(fresh["session_override_keys"], ["codex_enabled"])

        # Merging >32 distinct profile overrides must raise rather than silently dropping existing target profiles!
        with self.assertRaisesRegex(ValueError, "at most 32"):
            adopt_session_override(self.prefs_path, source_key="conv-extra1", target_key="chat:full32")
        preserved = read_prefs(self.prefs_path, session_key="chat:full32")
        self.assertEqual(len(preserved["profile_model_overrides"]), 32)
        self.assertNotIn("p_extra", preserved["profile_model_overrides"])

    def test_adopt_session_override_moves_temp_source_and_can_preserve_existing_target(self) -> None:
        source_new = "conv-new"
        target_new = "chat:fresh"
        source_prefs = write_prefs(self.prefs_path, {
            "orchestration_note": "Latest", "codex_enabled": False,
        }, session_key=source_new)
        result = adopt_session_override(self.prefs_path, source_key=f" {source_new} ", target_key=target_new)
        self.assertEqual(result, read_prefs(self.prefs_path, session_key=target_new))
        self.assertEqual(
            {key: result[key] for key in SESSION_PREF_FIELDS},
            {key: source_prefs[key] for key in SESSION_PREF_FIELDS},
        )
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["schema_version"], 4)
        self.assertNotIn(source_new, saved["session_overrides"])

        # Existing permanent override is preserved while stale temporary conv-* entry is cleaned up.
        source_stale = "conv-stale"
        target_existing = "chat:existing"
        existing_prefs = write_prefs(
            self.prefs_path, {"orchestration_note": "KeepMe", "codex_enabled": True}, session_key=target_existing
        )
        write_prefs(self.prefs_path, {"orchestration_note": "Temp", "codex_enabled": False}, session_key=source_stale)
        preserved = adopt_session_override(
            self.prefs_path, source_key=source_stale, target_key=target_existing, merge_into_existing=False,
        )
        self.assertEqual(preserved["orchestration_note"], existing_prefs["orchestration_note"])
        self.assertIs(preserved["codex_enabled"], True)
        saved_after = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertNotIn(source_stale, saved_after["session_overrides"])

        # Non-temporary permanent keys cannot be stolen or accepted as source_key (even when source == target).
        for bad_target in ("chat:other", target_existing):
            with self.assertRaisesRegex(ValueError, "temporary 'conv-'"):
                adopt_session_override(self.prefs_path, source_key=target_existing, target_key=bad_target)

        expected_fresh = read_prefs(self.prefs_path, session_key=target_new)
        with mock.patch("codex_mcp.prefs.os.replace") as replace:
            for no_op_source in (source_new, "conv-missing"):
                self.assertEqual(
                    adopt_session_override(self.prefs_path, source_key=no_op_source, target_key=target_new),
                    expected_fresh,
                )
            self.assertEqual(
                adopt_session_override(self.prefs_path, source_key="conv-same", target_key="conv-same"),
                read_prefs(self.prefs_path, session_key="conv-same"),
            )
            replace.assert_not_called()

    def test_adopt_session_override_validates_both_keys_and_skips_missing_file_write(self) -> None:
        for source, target in (("bad/key", "chat:target"), ("conv-source", "")):
            with self.subTest(source=source, target=target), self.assertRaisesRegex(ValueError, "session_key"):
                adopt_session_override(self.prefs_path, source_key=source, target_key=target)
        result = adopt_session_override(self.prefs_path, source_key="conv-source", target_key="chat:target")
        self.assertEqual(result, read_prefs(self.prefs_path, session_key="chat:target"))
        self.assertFalse(self.prefs_path.exists())

    def test_session_key_validation(self) -> None:
        for key in ("a01", "A._:-9", "x" * 64):
            with self.subTest(key=key):
                self.assertEqual(validate_session_key(f"  {key}\t"), key)
        for key in (None, True, 123, "", "  ", "ab", "x" * 65, "-chat", "a/b", "a b", "聊天一"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "session_key"):
                validate_session_key(key)

    def test_session_override_limit_allows_updates_and_reset(self) -> None:
        snapshot = {key: DEFAULT_PREFS[key] for key in SESSION_PREF_FIELDS}
        self.prefs_path.write_text(json.dumps({
            "schema_version": 3, "session_overrides": {f"chat:{i}": snapshot for i in range(4096)},
        }), encoding="utf-8")
        original = self.prefs_path.read_bytes()
        with self.assertRaisesRegex(ValueError, "4096"):
            self.client.set_prefs({"codex_enabled": False}, session_key="chat:new")
        self.assertEqual(self.prefs_path.read_bytes(), original)
        updated = self.client.set_prefs({"codex_enabled": False}, session_key="chat:0")
        self.assertEqual(updated["session_override_count"], 4096)
        self.assertIs(updated["codex_enabled"], False)
        reset = self.client.set_prefs({}, session_key="chat:0", reset_session_override=True)
        self.assertEqual(reset["session_override_count"], 4095)
        self.assertEqual(self.client.set_prefs({"codex_enabled": False}, session_key="chat:new")["session_override_count"], 4096)

    def test_project_key_shares_nearest_git_root(self) -> None:
        repo = self.root / "Repo"
        nested = repo / "sub" / "dir"
        nested.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        key = normalize_project_key(str(repo))
        absolute = repo.resolve().as_posix()
        self.assertEqual(key, absolute.lower() if os.name == "nt" else absolute)
        self.assertEqual(normalize_project_key(str(nested)), key)
        if os.name == "nt":
            self.assertEqual(normalize_project_key(nested.as_posix().swapcase() + "/"), key)
        subprocess.run(["git", "init", "-q", str(nested)], check=True, capture_output=True)
        self.assertNotEqual(normalize_project_key(str(nested)), key)

    def test_project_key_windows_paths_preserve_roots(self) -> None:
        for cwd, key in (
            ("E:/Work\\Project/", "e:/work/project"),
            ("E:/", "e:/"),
            ("//Server/Share/", "//server/share/"),
        ):
            with (
                self.subTest(cwd=cwd),
                mock.patch("codex_mcp.prefs._resolve_project_directory", return_value=PureWindowsPath(cwd)),
                mock.patch("codex_mcp.prefs._git_root", return_value=None),
                mock.patch("codex_mcp.prefs.os", name="windows_os") as windows_os,
            ):
                windows_os.name = "nt"
                self.assertEqual(normalize_project_key(cwd), key)

    def test_project_key_rejects_invalid_paths(self) -> None:
        for cwd in ("", "   ", ".", "../project", "project", "C:foo", "C:", str(self.root) + "\0"):
            with self.subTest(cwd=cwd), self.assertRaisesRegex(ValueError, "absolute directory"):
                normalize_project_key(cwd)
        file_path = self.root / "file"
        file_path.touch()
        with self.assertRaisesRegex(ValueError, "must be a directory"):
            normalize_project_key(str(file_path))

    def test_concurrent_process_saves_keep_both_sparse_overrides(self) -> None:
        script = """
from pathlib import Path
import sys
import time
from codex_mcp import prefs

load_prefs = prefs._load_prefs
def delayed_load(path):
    saved = load_prefs(path)
    time.sleep(0.4)
    return saved

prefs._load_prefs = delayed_load
prefs.write_prefs(Path(sys.argv[1]), {"orchestration_note": sys.argv[2]}, session_key=sys.argv[2])
"""

        def save(session_key: str) -> None:
            subprocess.run(
                [sys.executable, "-c", script, str(self.prefs_path), session_key],
                cwd=project,
                env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
                check=True, capture_output=True, timeout=15,
            )

        project = self.root / "SharedProject"
        project.mkdir()
        sessions = ("chat:one", "chat:two")
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(save, sessions))
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["session_overrides"], {
            key: {"orchestration_note": key} for key in sessions
        })

    def test_list_models_exposes_current_preferences(self) -> None:
        self.client.set_prefs({"codex_enabled": True})
        self.rpc.side_effect = None
        self.rpc.return_value = {"data": [{"id": "gpt-6.2-sol"}]}
        for note in ("First", "Updated"):
            self.client.set_prefs({"orchestration_note": note})
            self.assertEqual(self.client.list_models()["user_prefs"], self.client.get_prefs())
            self.assertEqual(self.client.list_models()["user_prefs"]["orchestration_note"], note)
        self.client.set_prefs({"orchestration_note": "Session note"}, session_key="chat:one")
        self.assertEqual(self.client.list_models(session_key="chat:one")["user_prefs"], self.client.get_prefs("chat:one"))
        self.assertEqual(self.client.list_models()["user_prefs"]["orchestration_note"], "Updated")
        self.rpc.assert_called_with("model/list", {}, timeout_sec=15.0)


class TestPreferenceResolution(ClientTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.set_prefs({"codex_enabled": True})
        self.enterContext(mock.patch.object(self.client, "_execute_turn", side_effect=self._fake_turn))
        self.cwd = str(self.root)
        self.session_key = "chat:one"

    @staticmethod
    def _fake_turn(**kwargs):
        return {
            "text": "ok",
            "cwd": kwargs["cwd"],
            "model": kwargs["model"],
            "reasoning_effort": kwargs["reasoning_effort"],
        }

    def _start_task(self, **kwargs):
        workers = []

        def create_thread(**options):
            worker = threading.Thread(**options)
            workers.append(worker)
            return worker

        with mock.patch("codex_mcp.client.threading", wraps=threading) as client_threading:
            client_threading.Thread.side_effect = create_thread
            initial = self.client.start_task(**kwargs)
        workers[0].join(timeout=5)
        self.assertFalse(workers[0].is_alive(), "Background job did not finish")
        result = self.client.task_status(initial["job_id"])
        self.assertEqual(result["status"], "completed", result["error"])
        for key in ("model", "reasoning_effort"):
            self.assertEqual(result["result"][key], initial[key])
        return result["result"]

    def test_manual_mode_overrides_all_entry_points_and_allows_user_model(self) -> None:
        self.client.set_prefs({
            "mode": "manual",
            "manual_model": "gpt-6.2-astra",
            "manual_reasoning_effort": "ultra",
        })
        common = {"cwd": self.cwd, "model": "other", "reasoning_effort": "low"}
        for name, invoke, arguments in (
            ("ask", self.client.ask, {"prompt": "Check"}),
            ("run_task", self.client.run_task, {"prompt": "Check"}),
            ("start_task", self._start_task, {"prompt": "Check"}),
            ("review", self.client.review, {"acceptance_criteria": "Check"}),
            ("generate_image", self.client.generate_image, {"prompt": "Check"}),
        ):
            with self.subTest(name=name):
                result = invoke(**common, **arguments)
                self.assertEqual(result["model"], "gpt-6.2-astra")
                self.assertEqual(result["reasoning_effort"], "ultra")

    def test_auto_mode_selects_models_and_effort_for_each_entry_point(self) -> None:
        self.client.set_prefs({
            "auto_primary_model": "global-sol",
        })
        self.client.set_prefs({
            "auto_primary_model": "session-sol",
            "auto_review_model": "user-astra",
            "auto_effort_by_stage": {"plan": "xhigh", "execute": "max", "review": "low"},
        }, session_key=self.session_key)
        cases = [
            ("ask", self.client.ask, {"prompt": "Check"}, "session-sol", "xhigh"),
            ("run_task", self.client.run_task, {"prompt": "Check"}, "session-sol", "max"),
            ("start_task", self._start_task, {"prompt": "Check"}, "session-sol", "max"),
            ("review", self.client.review, {"acceptance_criteria": "Check"}, "user-astra", "low"),
            (
                "scoped review", self.client.review,
                {"acceptance_criteria": "Check", "paths": ["src/"]}, "user-astra", "low",
            ),
            (
                "review with empty paths", self.client.review,
                {"acceptance_criteria": "Check", "paths": []}, "user-astra", "low",
            ),
            ("generate_image", self.client.generate_image, {"prompt": "Check"}, "session-sol", "max"),
        ]
        for tier in ("simple", "medium", "complex"):
            cases.extend([
                (f"run_task {tier}", self.client.run_task, {"prompt": "Check", "task_tier": tier}, "session-sol", "max"),
                (f"start_task {tier}", self._start_task, {"prompt": "Check", "task_tier": tier}, "session-sol", "max"),
            ])
        for name, invoke, arguments, default_model, default_effort in cases:
            with self.subTest(name=name):
                result = invoke(cwd=self.cwd, session_key=f" {self.session_key} ", **arguments)
                self.assertEqual(result["model"], default_model)
                self.assertEqual(result["reasoning_effort"], default_effort)
                result = invoke(cwd=self.cwd, session_key=self.session_key, model="other-sol", reasoning_effort="ultra", **arguments)
                self.assertEqual(result["model"], "other-sol")
                self.assertEqual(result["reasoning_effort"], "ultra")
        history = self.client.telemetry.get_snapshot()["history"]
        self.assertEqual(len(history), len(cases) * 2)
        self.assertTrue(all(record["session_key"] == self.session_key for record in history))

    def test_session_manual_mode_has_one_model_and_effort_for_all_stages(self) -> None:
        self.client.set_prefs({
            "mode": "manual", "manual_model": "fixed-astra", "manual_reasoning_effort": "xhigh",
        }, session_key=self.session_key)
        for invoke, args in (
            (self.client.ask, {"prompt": "Plan"}),
            (self.client.run_task, {"prompt": "Execute"}),
            (self._start_task, {"prompt": "Execute background"}),
            (self.client.review, {"acceptance_criteria": "Review"}),
        ):
            with self.subTest(invoke=invoke):
                result = invoke(cwd=self.cwd, session_key=self.session_key, model="try-override", reasoning_effort="low", **args)
                self.assertEqual((result["model"], result["reasoning_effort"]), ("fixed-astra", "xhigh"))

    def test_ask_uses_thread_cwd_and_rejects_a_conflicting_cwd(self) -> None:
        self.client.set_prefs({
            "auto_primary_model": "thread-sol", "auto_effort_by_stage": {"plan": "ultra"},
        }, session_key=self.session_key)
        with mock.patch.object(self.client, "_get_ask_cwd", return_value=self.cwd):
            new = self.client.ask(prompt="New")
        self.assertEqual((new["model"], new["reasoning_effort"]), ("gpt-6.2-sol", "medium"))

        self.rpc.side_effect = None
        self.rpc.return_value = {"thread": {"id": "saved", "cwd": self.cwd}, "sandbox": {"type": "readOnly"}}
        resumed = self.client.ask(prompt="Resume", thread_id="saved", session_key=self.session_key)
        self.assertEqual((resumed["cwd"], resumed["model"], resumed["reasoning_effort"]), (
            self.cwd, "thread-sol", "ultra",
        ))
        self.rpc.assert_called_once_with("thread/resume", {"threadId": "saved"}, timeout_sec=15.0)
        self.assertEqual(self.client.ask(prompt="Continue", thread_id="saved", cwd=self.cwd, session_key=self.session_key), resumed)
        global_result = self.client.ask(prompt="Continue", thread_id="saved", cwd=self.cwd)
        self.assertEqual((global_result["model"], global_result["reasoning_effort"]), ("gpt-6.2-sol", "medium"))
        with self.assertRaisesRegex(ValueError, "conflicts with thread"):
            self.client.ask(prompt="Wrong directory", thread_id="saved", cwd=str(self.root.parent))
        self.assertEqual(self.client._execute_turn.call_count, 4)
        self.rpc.assert_called_once()

    def test_execution_tools_reject_threads_in_another_worktree_before_submission(self) -> None:
        thread_root = self.root / "ThreadRepo"
        requested = self.root / "OtherRepo"
        for directory in (thread_root, requested):
            directory.mkdir()
            subprocess.run(["git", "init", "-q", str(directory)], check=True, capture_output=True)
        self.rpc.side_effect = None
        self.rpc.return_value = {"thread": {"cwd": str(thread_root)}, "sandbox": {"type": "workspaceWrite"}}
        for invoke, thread_id in ((self.client.run_task, "saved-run"), (self.client.start_task, "saved-start")):
            with self.subTest(invoke=invoke):
                with self.assertRaisesRegex(ValueError, "cwd conflicts with thread"):
                    invoke(prompt="Wrong workspace", cwd=str(requested), thread_id=thread_id)
        self.assertEqual(self.rpc.call_args_list, [
            mock.call("thread/resume", {"threadId": thread_id}, timeout_sec=15.0)
            for thread_id in ("saved-run", "saved-start")
        ])
        self.client._execute_turn.assert_not_called()
        self.assertEqual(self.client._jobs, {})

    def test_execution_tools_accept_threads_in_the_same_worktree(self) -> None:
        nested = self.root / "src"
        nested.mkdir()
        subprocess.run(["git", "init", "-q", self.cwd], check=True, capture_output=True)
        self.client._threads["tracked"] = {"cwd": str(nested), "sandbox": "workspace-write"}
        for invoke in (self.client.run_task, self._start_task):
            with self.subTest(invoke=invoke):
                result = invoke(prompt="Continue task", cwd=self.cwd, thread_id="tracked")
                self.assertEqual(result["cwd"], self.cwd)
        self.rpc.assert_not_called()

    def test_ask_rejects_tracked_writable_and_resumed_unverified_sandboxes(self) -> None:
        self.client._threads["tracked-write"] = {"cwd": self.cwd, "sandbox": "workspace-write"}
        with self.assertRaisesRegex(ValueError, "read-only sandbox"):
            self.client.ask(prompt="Continue", thread_id="tracked-write")
        self.rpc.assert_not_called()

        self.rpc.side_effect = None
        for thread_id, sandbox in (
            ("saved-write", {"type": "workspaceWrite"}),
            ("saved-full-access", {"type": "dangerFullAccess"}),
            ("saved-unknown", None),
        ):
            with self.subTest(thread_id=thread_id):
                self.rpc.return_value = {"cwd": self.cwd, "sandbox": sandbox}
                with self.assertRaisesRegex(ValueError, "read-only sandbox"):
                    self.client.ask(prompt="Continue", thread_id=thread_id)
                self.rpc.assert_called_with("thread/resume", {"threadId": thread_id}, timeout_sec=15.0)
        self.client._execute_turn.assert_not_called()

    def test_start_task_keeps_submitted_model_when_session_preferences_change(self) -> None:
        initial_patch = {"auto_primary_model": "submit-sol", "auto_effort_by_stage": {"execute": "xhigh"}}
        self.client.set_prefs(initial_patch, session_key=self.session_key)
        with mock.patch("codex_mcp.client.threading.Thread") as thread:
            job = self.client.start_task(prompt="Execute", cwd=self.cwd, session_key=self.session_key, sandbox="read-only")
            self.client.set_prefs({
                "auto_primary_model": "later-sol", "auto_effort_by_stage": {"execute": "low"},
            }, session_key=self.session_key)
            thread.call_args.kwargs["target"]()
        status = self.client.task_status(job["job_id"])
        self.assertEqual(status["status"], "completed", status["error"])
        for payload in (job, status["result"]):
            self.assertEqual((payload["model"], payload["reasoning_effort"]), ("submit-sol", "xhigh"))

    def test_execution_in_same_workspace_uses_independent_session_preferences(self) -> None:
        self.client.set_prefs({"auto_primary_model": "first-sol", "codex_enabled": True}, session_key="chat:one")
        self.client.set_prefs({"auto_primary_model": "second-sol", "codex_enabled": True}, session_key="chat:two")
        self.client.set_prefs({"codex_enabled": False})

        for key, model in (("chat:one", "first-sol"), ("chat:two", "second-sol")):
            result = self.client.ask(cwd=self.cwd, prompt="Check", session_key=key)
            self.assertEqual(result["model"], model)
        with self.assertRaisesRegex(RuntimeError, "CODEX_DISABLED"):
            self.client.ask(cwd=self.cwd, prompt="Check", session_key="chat:new")

    def test_auto_fallbacks_and_high_cost_guard(self) -> None:
        self.client.set_prefs({"auto_primary_model": "", "auto_review_model": ""})
        with mock.patch.dict(os.environ, {"CODEX_PRIMARY_MODEL": "env-sol"}):
            result = self.client.review(cwd=self.cwd, acceptance_criteria="Check")
            self.assertEqual(result["model"], "env-sol")
        self.assertEqual(self.client.ask(cwd=self.cwd, prompt="Check")["model"], "gpt-6.2-sol")

        ask = {"cwd": self.cwd, "prompt": "Check", "model": "primary-astra"}
        # Astra is usable by default without needing allow_high_cost_model
        self.assertEqual(self.client.ask(**ask)["model"], "primary-astra")

        # Optional env-configured high-cost guard still enforces when explicitly enabled
        self.client.set_prefs({"block_high_cost_models": True})
        with mock.patch.dict(os.environ, {"CODEX_HIGH_COST_MODELS": "legacy-expensive"}):
            exp_ask = {"cwd": self.cwd, "prompt": "Check", "model": "legacy-expensive"}
            with self.assertRaisesRegex(ValueError, "high-cost model"):
                self.client.ask(**exp_ask)
            self.assertEqual(self.client.ask(**exp_ask, allow_high_cost_model=True)["model"], "legacy-expensive")

        self.client.set_prefs({"auto_primary_model": "primary-astra", "auto_review_model": "review-astra"})
        self.assertEqual(self.client.ask(**ask)["model"], "primary-astra")
        self.assertEqual(self.client.ask(cwd=self.cwd, prompt="Check", model="review-astra")["model"], "review-astra")
        self.client.set_prefs({"auto_review_model": ""}, session_key=self.session_key)
        self.assertEqual(self.client.review(cwd=self.cwd, session_key=self.session_key, acceptance_criteria="Check")["model"], "primary-astra")
        self.client.set_prefs({"block_high_cost_models": False})
        self.assertEqual(self.client.ask(cwd=self.cwd, prompt="Check", model="other-astra")["model"], "other-astra")

    def test_empty_manual_model_uses_effective_primary_and_ignores_call_arguments(self) -> None:
        self.client.set_prefs({"mode": "manual", "manual_model": "", "auto_primary_model": "user-sol"})
        result = self.client.ask(cwd=self.cwd, prompt="Check", model="other-sol", reasoning_effort="high")
        self.assertEqual(result["model"], "user-sol")
        self.assertEqual(result["reasoning_effort"], "medium")


class TestResetCredits(ClientTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.set_prefs({"codex_enabled": True})
        self.quota = {
            "available": True,
            "reset_credits_available": 2,
            "primary": {"remaining_percent": 10},
            "secondary": {"remaining_percent": 20, "resets_at": NOW + 24 * 3600},
        }
        self.live_quota = self.client.get_rate_limits
        self.refresh = self.enterContext(mock.patch.object(self.client, "get_rate_limits", return_value=self.quota))
        self.enterContext(mock.patch("codex_mcp.client.time.time", return_value=NOW))

    def test_manual_consume_all_outcomes_and_refresh_order(self) -> None:
        calls = mock.Mock()
        calls.attach_mock(self.rpc, "rpc")
        calls.attach_mock(self.refresh, "refresh")
        self.rpc.side_effect = None
        for outcome in ("reset", "nothingToReset", "noCredit", "alreadyRedeemed"):
            with self.subTest(outcome=outcome):
                calls.reset_mock()
                self.rpc.return_value = {"outcome": outcome}
                result = self.client.consume_reset_credit(credit_id="card-1", idempotency_key="key-1")
                self.assertEqual(result, {
                    "account_id": "default", "pool": self.client.get_accounts_status(),
                    "ok": outcome in ("reset", "alreadyRedeemed"),
                    "outcome": outcome,
                    "idempotency_key": "key-1",
                    "quota": self.quota,
                })
                self.assertEqual(calls.mock_calls, [
                    mock.call.rpc(CONSUME_RPC, {"idempotencyKey": "key-1", "creditId": "card-1"}, timeout_sec=15.0),
                    mock.call.refresh(force=True),
                ])

    def test_manual_consume_rejects_switch_after_confirmation(self) -> None:
        self.client.set_prefs({"codex_accounts": [
            {"id": aid, "label": aid, "codex_home": str(self.root)} for aid in ("a", "b")
        ]})
        confirmed_account = self.client.switch_account("a")["active_account"]["id"]
        self.client.switch_account("b")
        with self.assertRaisesRegex(ValueError, "Active Codex account changed"):
            self.client.consume_reset_credit(expected_account_id=confirmed_account)
        self.client.ensure_started.assert_not_called()
        self.rpc.assert_not_called()
        self.refresh.assert_not_called()

        self.rpc.side_effect = None
        self.rpc.return_value = {"outcome": "reset"}
        self.assertTrue(self.client.consume_reset_credit(expected_account_id="b")["ok"])
        self.rpc.assert_called_once()

    def test_automatic_use_hard_checks_block_rpc(self) -> None:
        cases = (
            ("allow_model_auto_use", {"allow_model_auto_use": False}, {}),
            ("quota.available", {}, {"available": False}),
            ("reset_credits_available", {"min_reset_credits_reserve": 2}, {}),
            ("primary.remaining_percent", {}, {"primary": None}),
            ("primary.remaining_percent", {}, {"primary": {"remaining_percent": 11}}),
            (
                "secondary.remaining_percent",
                {},
                {"secondary": {"remaining_percent": 21, "resets_at": NOW + 24 * 3600}},
            ),
            (
                "max_hours_to_weekly_reset",
                {},
                {"secondary": {"remaining_percent": 20, "resets_at": NOW + 24 * 3600 + 1}},
            ),
            (
                "max_hours_to_weekly_reset",
                {},
                {"secondary": {"remaining_percent": 20, "resets_at": "invalid"}},
            ),
        )
        for failed_check, policy_updates, quota_updates in cases:
            with self.subTest(check=failed_check, quota_updates=quota_updates):
                self.refresh.reset_mock()
                self.refresh.return_value = {**self.quota, **quota_updates}
                policy = {**DEFAULT_PREFS["reset_credit_policy"], "allow_model_auto_use": True, **policy_updates}
                self.client.set_prefs({"reset_credit_policy": policy})
                result = self.client.use_reset_credit()
                self.assertEqual(result, {
                    "ok": False, "eligible": False, "dry_run": False, "failed_checks": [failed_check],
                    "policy": policy, "quota": self.refresh.return_value,
                })
                self.refresh.assert_called_once_with(force=True)
        self.rpc.assert_not_called()

    def test_eligible_dry_run_does_not_consume(self) -> None:
        policy = self.client.set_prefs({"reset_credit_policy": {"allow_model_auto_use": True}})["reset_credit_policy"]
        result = self.client.use_reset_credit(dry_run=True, reason="Confirm the thresholds")
        self.assertEqual(result, {
            "ok": False, "eligible": True, "dry_run": True, "failed_checks": [], "policy": policy, "quota": self.quota,
        })
        self.refresh.assert_called_once_with(force=True)
        self.rpc.assert_not_called()

    def test_missing_weekly_data_blocks_automatic_use_even_with_permissive_thresholds(self) -> None:
        for secondary, min_percent, max_hours, failed in (
            (None, 20, 24, ["secondary.remaining_percent", "max_hours_to_weekly_reset"]),
            (None, 20, 0, ["secondary.remaining_percent"]),
            (None, 100, 24, ["secondary.remaining_percent", "max_hours_to_weekly_reset"]),
            (None, 100, 0, ["secondary.remaining_percent"]),
            ({"remaining_percent": 20}, 20, 24, ["max_hours_to_weekly_reset"]),
            ({"remaining_percent": None}, 100, 0, ["secondary.remaining_percent"]),
        ):
            with self.subTest(secondary=secondary, min_percent=min_percent, max_hours=max_hours):
                self.refresh.return_value = {**self.quota, "secondary": secondary}
                self.client.set_prefs({"reset_credit_policy": {
                    "allow_model_auto_use": True,
                    "min_weekly_remaining_percent": min_percent,
                    "max_hours_to_weekly_reset": max_hours,
                }})
                result = self.client.use_reset_credit()
                self.assertFalse(result["eligible"])
                self.assertFalse(result["ok"])
                self.assertEqual(result["failed_checks"], failed)
        self.rpc.assert_not_called()

    def test_missing_primary_data_blocks_automatic_use_at_both_threshold_extremes(self) -> None:
        for primary in (None, {"remaining_percent": None}):
            for threshold in (0, 100):
                with self.subTest(primary=primary, threshold=threshold):
                    self.refresh.return_value = {**self.quota, "primary": primary}
                    self.client.set_prefs({"reset_credit_policy": {
                        "allow_model_auto_use": True,
                        "min_5h_remaining_percent": threshold,
                        "min_weekly_remaining_percent": threshold,
                        "max_hours_to_weekly_reset": 0,
                    }})
                    self.refresh.return_value["secondary"] = {"remaining_percent": 0}
                    result = self.client.use_reset_credit()
                    self.assertFalse(result["eligible"])
                    self.assertEqual(result["failed_checks"], ["primary.remaining_percent"])
        self.rpc.assert_not_called()

    def test_live_quota_preserves_missing_used_percent_and_blocks_consumption(self) -> None:
        self.refresh.side_effect = self.live_quota
        self.client.set_prefs({"reset_credit_policy": {
            "allow_model_auto_use": True,
            "min_5h_remaining_percent": 100,
            "min_weekly_remaining_percent": 100,
            "max_hours_to_weekly_reset": 0,
        }})
        self.rpc.side_effect = None
        self.rpc.return_value = {
            "rateLimits": {
                "primary": {"windowDurationMins": 300},
                "secondary": {"windowDurationMins": 10080, "usedPercent": None},
            },
            "rateLimitResetCredits": {"availableCount": 2},
        }

        result = self.client.use_reset_credit()

        self.assertFalse(result["eligible"])
        self.assertEqual(result["failed_checks"], ["primary.remaining_percent", "secondary.remaining_percent"])
        for name in ("primary", "secondary"):
            self.assertIsNone(result["quota"][name]["used_percent"])
            self.assertIsNone(result["quota"][name]["remaining_percent"])
        self.rpc.assert_called_once_with(READ_RPC, {}, timeout_sec=15.0)

    def test_weekly_checks_with_unrestricted_settings_and_valid_timestamps(self) -> None:
        for secondary, min_percent, max_hours in (
            ({"remaining_percent": 20}, 20, 0),
            ({"remaining_percent": 20, "resets_at": NOW + 48 * 3600}, 20, 0),
            ({"remaining_percent": 20, "resets_at": NOW - 1}, 20, 24),
            ({"remaining_percent": 20, "resets_at": "2023-11-15T22:13:20Z"}, 20, 24),
        ):
            with self.subTest(secondary=secondary, min_percent=min_percent, max_hours=max_hours):
                self.refresh.return_value = {**self.quota, "secondary": secondary}
                self.client.set_prefs({"reset_credit_policy": {
                    "allow_model_auto_use": True,
                    "min_weekly_remaining_percent": min_percent,
                    "max_hours_to_weekly_reset": max_hours,
                }})
                self.assertTrue(self.client.use_reset_credit(dry_run=True)["eligible"])
        self.rpc.assert_not_called()

    def test_eligible_use_consumes_with_uuid_and_returns_refreshed_quota(self) -> None:
        policy = self.client.set_prefs({"reset_credit_policy": {"allow_model_auto_use": True}})["reset_credit_policy"]
        windows = {
            "primary": {"usedPercent": 90, "windowDurationMins": 300},
            "secondary": {"usedPercent": 80, "windowDurationMins": 10080, "resetsAt": NOW + 24 * 3600},
        }
        self.refresh.side_effect = self.live_quota
        self.rpc.side_effect = [
            {"rateLimits": windows, "rateLimitResetCredits": {"availableCount": 2}},
            {"outcome": "reset"},
            {
                "rateLimits": {**windows, "primary": {"usedPercent": 0, "windowDurationMins": 300}},
                "rateLimitResetCredits": {"availableCount": 1},
            },
        ]

        result = self.client.use_reset_credit(reason="Continue the task")

        key = result["idempotency_key"]
        self.assertEqual(uuid.UUID(key).version, 4)
        quota = result["quota"]
        self.assertEqual(quota["reset_credits_available"], 1)
        self.assertEqual(quota["primary"]["remaining_percent"], 100)
        self.assertEqual(result, {
            "ok": True, "outcome": "reset", "idempotency_key": key, "quota": quota,
            "account_id": "default", "pool": self.client.get_accounts_status(),
            "eligible": True, "policy": policy,
        })
        self.assertEqual(self.rpc.call_args_list, [
            mock.call(READ_RPC, {}, timeout_sec=15.0),
            mock.call(CONSUME_RPC, {"idempotencyKey": key}, timeout_sec=15.0),
            mock.call(READ_RPC, {}, timeout_sec=15.0),
        ])
        self.assertEqual(self.refresh.call_args_list, [mock.call(force=True), mock.call(force=True)])

    def test_consume_reset_credit_rejects_unexpected_payload_without_keyerror(self) -> None:
        self.rpc.side_effect = None
        self.rpc.return_value = {"unexpected": True}
        with self.assertRaisesRegex(RuntimeError, "unexpected payload"):
            self.client.consume_reset_credit(idempotency_key="key-bad")

    def test_live_quota_parses_credit_details_and_reset_eligible_hint(self) -> None:
        self.refresh.side_effect = self.live_quota
        self.rpc.side_effect = None
        self.rpc.return_value = {
            "ordinaryUsageAllowed": True,
            "rateLimits": {
                "primary": {"usedPercent": 10, "windowDurationMins": 300, "resetsAt": NOW + 7200},
                "secondary": {"usedPercent": 94, "windowDurationMins": 10080, "resetsAt": NOW + 86400},
            },
            "rateLimitResetCredits": {
                "availableCount": 2,
                "credits": [
                    {"id": "crd-1", "status": "available", "resetType": "codexRateLimits", "grantedAt": NOW - 100, "title": "Bonus Card"},
                ],
            },
        }
        quota = self.client.get_rate_limits(force=True)
        self.assertIs(quota["reset_eligible_hint"], False)
        self.assertEqual(len(quota["reset_credits"]), 1)
        self.assertEqual(quota["reset_credits"][0]["id"], "crd-1")
        self.assertEqual(quota["reset_credits"][0]["title"], "Bonus Card")

    def test_multi_scenario_or_and_multi_condition_and_evaluation(self) -> None:
        scenarios = [
            {
                "id": "sc-5h",
                "name": "5h exhausted",
                "enabled": True,
                "conditions": [
                    {"metric": "primary_remaining_percent", "op": "lte", "value": 0},
                ],
            },
            {
                "id": "sc-7d",
                "name": "Weekly low near reset",
                "enabled": True,
                "conditions": [
                    {"metric": "secondary_remaining_percent", "op": "lte", "value": 10},
                    {"metric": "hours_to_weekly_reset", "op": "lte", "value": 24},
                ],
            },
        ]
        self.client.set_prefs({
            "reset_credit_policy": {
                "allow_model_auto_use": True,
                "min_reset_credits_reserve": 1,
                "scenarios": scenarios,
            }
        })
        # Scenario 1 fails (5h=90%), Scenario 2 passes (weekly=6% <= 10% AND hours=12 <= 24) -> OR triggers!
        self.refresh.return_value = {
            "available": True,
            "ordinary_usage_allowed": True,
            "reset_credits_available": 2,
            "primary": {"remaining_percent": 90, "resets_at": NOW + 3600},
            "secondary": {"remaining_percent": 6, "resets_at": NOW + 12 * 3600},
        }
        dry = self.client.use_reset_credit(dry_run=True)
        self.assertTrue(dry["eligible"])
        self.assertEqual(dry["matched_scenario"]["id"], "sc-7d")
        self.assertEqual(len(dry["scenario_results"]), 2)
        self.assertFalse(dry["scenario_results"][0]["matched"])
        self.assertTrue(dry["scenario_results"][1]["matched"])

        # Neither scenario matches when weekly reset is 48h away -> ineligible.
        self.refresh.return_value["secondary"]["resets_at"] = NOW + 48 * 3600
        blocked = self.client.use_reset_credit(dry_run=True)
        self.assertFalse(blocked["eligible"])
        self.assertIn("no_matching_scenario", blocked["failed_checks"])

        # Disabled scenario or empty conditions fail closed.
        self.client.set_prefs({
            "reset_credit_policy": {
                "allow_model_auto_use": True,
                "scenarios": [
                    {"id": "sc-off", "name": "off", "enabled": False, "conditions": [{"metric": "primary_remaining_percent", "op": "lte", "value": 100}]},
                    {"id": "sc-empty", "name": "empty", "enabled": True, "conditions": []},
                ],
            }
        })
        closed = self.client.use_reset_credit(dry_run=True)
        self.assertFalse(closed["eligible"])
        self.assertIn("no_matching_scenario", closed["failed_checks"])
        self.rpc.assert_not_called()

    def test_condition_and_scenario_priorities_with_ties(self) -> None:
        # Scenario P2 is listed first, P1 second -> P1 must be evaluated and matched first.
        scenarios = [
            {
                "id": "sc-low",
                "name": "Low priority match",
                "enabled": True,
                "priority": 2,
                "conditions": [
                    {"metric": "primary_remaining_percent", "op": "lte", "value": 50, "priority": 1},
                ],
            },
            {
                "id": "sc-high",
                "name": "High priority with tied P1 conditions + P2 condition",
                "enabled": True,
                "priority": 1,
                "conditions": [
                    {"metric": "hours_to_weekly_reset", "op": "lte", "value": 24, "priority": 2},
                    {"metric": "primary_remaining_percent", "op": "lte", "value": 10, "priority": 1},
                    {"metric": "secondary_remaining_percent", "op": "lte", "value": 20, "priority": 1},
                ],
            },
        ]
        self.client.set_prefs({
            "reset_credit_policy": {
                "allow_model_auto_use": True,
                "min_reset_credits_reserve": 0,
                "scenarios": scenarios,
            }
        })
        self.refresh.return_value = {
            "available": True,
            "ordinary_usage_allowed": True,
            "reset_credits_available": 2,
            "primary": {"remaining_percent": 5, "resets_at": NOW + 3600},
            "secondary": {"remaining_percent": 15, "resets_at": NOW + 12 * 3600},
        }
        res = self.client.use_reset_credit(dry_run=True)
        self.assertTrue(res["eligible"])
        self.assertEqual(res["matched_scenario"]["id"], "sc-high")
        self.assertEqual(res["matched_scenario"]["priority"], 1)
        self.assertEqual([s["id"] for s in res["scenario_results"]], ["sc-high", "sc-low"])
        groups = res["scenario_results"][0]["priority_groups"]
        self.assertEqual([g["priority"] for g in groups], [1, 2])
        self.assertEqual(groups[0]["condition_count"], 2)
        self.assertEqual(groups[0]["failed_conditions"], [])
        self.assertTrue(groups[0]["passed"])
        self.assertTrue(groups[1]["passed"])
        self.assertIsNone(res["scenario_results"][0]["blocking_priority"])

        # Make P1 pass and P2 fail in sc-high -> blocking_priority == 2, falls through to sc-low (P2).
        self.refresh.return_value["secondary"]["resets_at"] = NOW + 48 * 3600
        res2 = self.client.use_reset_credit(dry_run=True)
        self.assertTrue(res2["eligible"])
        self.assertEqual(res2["matched_scenario"]["id"], "sc-low")
        self.assertFalse(res2["scenario_results"][0]["matched"])
        self.assertEqual(res2["scenario_results"][0]["blocking_priority"], 2)

        # Make one of the tied P1 conditions fail -> blocking_priority == 1.
        self.refresh.return_value["secondary"]["remaining_percent"] = 80
        res3 = self.client.use_reset_credit(dry_run=True)
        self.assertEqual(res3["scenario_results"][0]["blocking_priority"], 1)

        # Invalid priorities are rejected by prefs validation.
        for bad_pri in (0, 100, "high"):
            with self.assertRaises(ValueError):
                self.client.set_prefs({
                    "reset_credit_policy": {
                        "scenarios": [{
                            "id": "sc-bad",
                            "enabled": True,
                            "conditions": [{"metric": "primary_remaining_percent", "op": "lte", "value": 5, "priority": bad_pri}],
                        }]
                    }
                })

    def test_5h_quota_guard_pauses_at_5_percent_records_reset_and_auto_resumes(self) -> None:
        reset_ts = NOW + 7200
        self.client._quota_cache = (
            0.0,
            {
                "available": True,
                "mode": "chatgpt_official",
                "ordinary_usage_allowed": True,
                "primary": {"used_percent": 95, "remaining_percent": 5, "window_minutes": 300, "resets_at": reset_ts},
                "secondary": {"used_percent": 40, "remaining_percent": 60, "window_minutes": 10080, "resets_at": NOW + 86400},
                "reset_credits_available": 2,
                "fetched_at": NOW,
            },
        )
        guard = self.client.evaluate_quota_guard()
        self.assertTrue(guard["paused"])
        self.assertEqual(guard["strategy_tier"], "paused_antigravity_only")
        self.assertEqual(guard["resets_at"], reset_ts)
        self.assertTrue(self.client._quota_guard_path.is_file())

        # Blocks execution while paused before resets_at.
        with self.assertRaisesRegex(RuntimeError, "CODEX_QUOTA_PAUSED"):
            self.client._ensure_codex_enabled(self.client.get_prefs())

        # After resets_at passes, live refresh reports restored quota -> auto-resumes!
        self.rpc.side_effect = None
        self.rpc.return_value = {
            "ordinaryUsageAllowed": True,
            "rateLimits": {
                "primary": {"usedPercent": 0, "windowDurationMins": 300, "resetsAt": reset_ts + 18000},
                "secondary": {"usedPercent": 40, "windowDurationMins": 10080, "resetsAt": NOW + 86400},
            },
            "rateLimitResetCredits": {"availableCount": 2},
        }
        with mock.patch("codex_mcp.client.time.time", return_value=reset_ts + 10):
            resumed = self.client.evaluate_quota_guard(allow_live_refresh=True)
            self.assertFalse(resumed["paused"])
            self.assertTrue(resumed["auto_resumed"])
            self.assertEqual(resumed["strategy_tier"], "normal")
            self.assertFalse(self.client._quota_guard_path.is_file())
            self.client._ensure_codex_enabled(self.client.get_prefs())


class TestTiboResetMonitor(ClientTestCase):
    published = 1796105580  # 2026-12-01 06:13 UTC, still November 30 in Pacific time
    noise = (
        "All right, we’re locking in. Only things being worked on are simplifications, more efficiency "
        "for more usage, groundbreaking features or new models. Sometimes you have to invest ahead of "
        "the curve, but feedback is clear that you all want things to get simpler. On it."
    )

    def setUp(self):
        super().setUp()
        self.client.set_prefs({"codex_enabled": True})
        self.clock = self.enterContext(mock.patch("codex_mcp.tibo_monitor.time.time", return_value=self.published))
        self.path = self.root / "tibo-cache.json"
        self.feed = mock.Mock(return_value="[]")
        self.reload()

    def reload(self):
        self.mon = tibo.TiboResetMonitor(self.path, fetcher=self.feed)

    def post(self, text, pid="1", **kwargs):
        return {"id": pid, "author_handle": "thsottiaux", "published_at": self.published, "text": text, **kwargs}

    def refresh(self, *posts):
        self.feed.return_value = json.dumps(posts)
        return self.mon.get_status(force=True)

    button_text = (
        "Sound on. You can now generate sound for all your animation work, game dev, podcasts, videos, ... "
        "or just for fun (generating one for my reset button right now). Things were weirdly silent before."
    )
    selfhosted = "did:plc:rcaom2u2hfsm3aqab5dfvhxs"
    eurosky = "did:plc:rcelwndiefenpjvnm6uood4t"

    def mirror(self, did=selfhosted, rkey="r_1-a", **record):
        return {"post": {"author": {"did": did}, "uri": f"at://{did}/app.bsky.feed.post/{rkey}",
                         "record": {"text": self.button_text, "createdAt": "2026-12-01T06:13:00Z", **record}}}

    def test_bluesky_mirror_identity_record_and_repost_boundaries(self):
        forged = self.mirror()
        forged["post"]["author"]["did"] = self.eurosky
        quote = self.mirror(text="Nice!", embed={"record": {"text": self.button_text}})
        quote["post"]["embed"] = {"record": {"value": {"text": self.button_text}}}
        rows = [self.mirror(), self.mirror(self.eurosky), quote, self.mirror(text="RT @other My reset button"),
                self.mirror(text="Reposted @other My reset button"), forged, self.mirror("did:plc:attacker"),
                {**self.mirror(), "reason": {"$type": "app.bsky.feed.defs#reasonRepost"}},
                self.mirror(rkey=""), self.mirror(rkey="bad/path"), self.mirror(rkey="foo?bar"),
                self.mirror(createdAt=None), self.mirror(createdAt="invalid"), self.mirror(text=None), None]
        first, second, plain, rt, repost = tibo.parse_feed_payload(json.dumps({"feed": rows}))
        for post, tag, handle in ((first, "selfhosted", "thsottiaux-mirr.selfhosted.social"),
                                  (second, "eurosky", "thsottiaux-bot.eurosky.social")):
            self.assertEqual(post["id"], f"bsky:{tag}:r_1-a")
            self.assertEqual(post["url"], f"https://bsky.app/profile/{handle}/post/r_1-a")
            self.assertTrue(post["author_verified"])
            self.assertEqual(post["author_handle"], "thsottiaux")
            self.assertEqual(post["source_provenance"], "bluesky_mirror")
            self.assertEqual(post["published_at"], self.published)
            self.assertEqual(post["text"], self.button_text)
            self.assertEqual(tibo.extract_reset_event(post)["kind"], "tease")
        self.assertEqual(plain["text"], "Nice!")
        self.assertEqual(tibo.extract_reset_event(plain)["kind"], "irrelevant")
        self.assertFalse(rt["author_verified"] or repost["author_verified"])

    def test_bluesky_only_exact_time_correlated_status_links_are_canonical(self):
        def link(delta):
            sid = ((self.published + delta) * 1000 - 1288834974657) << 22
            return f"https://x.com/thsottiaux/status/{sid}"

        for uri in (link(-121), link(121), link(0) + "?s=1", link(0) + "/photo/1", link(0).replace("https", "http"),
                    link(0).replace("x.com", "x.com.evil"), link(0).replace("thsottiaux", "other")):
            with self.subTest(uri=uri):
                item = self.mirror(facets=[{"features": [{"uri": uri}]}], text=link(0),
                                   embed={"record": {"external": {"uri": link(0)}}})
                post, = tibo.parse_bluesky_feed({"feed": [item]})
                self.assertEqual((post["id"], post["published_at"]), ("bsky:selfhosted:r_1-a", self.published))
        for delta, item in ((-120, self.mirror(facets=[{"features": [{"uri": link(500)}, {"uri": link(-120)}]}])),
                            (120, self.mirror(embed={"external": {"uri": link(120).replace("x.com", "www.twitter.com")}}))):
            post, = tibo.parse_bluesky_feed({"feed": [item]})
            self.assertEqual(post["id"], link(delta).split("/")[-1])
            self.assertEqual(post["url"], link(delta))
            self.assertEqual(post["published_at"], self.published + delta)
            self.assertEqual(post["published_iso"], tibo._iso(self.published + delta))

    def test_fxembed_envelope_identity_and_raw_text(self):
        author = {"id": 1953337039510003712, "screen_name": "ThSottiaux"}
        raw = {"type": "status", "id": 2134162240869916889, "author": author, "created_timestamp": self.published,
               "created_at": "2026-11-30T06:13:00Z", "text": self.noise, "raw_text": {"text": self.button_text},
               "quote": {"text": "Global reset in 4 hours"}, "url": "https://evil.test/"}
        payload = {"code": 200, "results": [raw]}
        for error in ({"code": 500}, {"stale": True}, {"errors": []}):
            self.assertEqual(tibo.parse_json_feed(json.dumps({**payload, **error})), [])
        invalid = [{"type": "user"}, {"id": "123x"}, {"reposted_by": {}}, {"author": None},
                   {"author": {**author, "id": "100"}}, {"author": {**author, "screen_name": "other"}}]
        payload["results"].extend([None, *({**raw, **bad} for bad in invalid)])
        post, = tibo.parse_feed_payload(json.dumps(payload))
        self.assertEqual(post["text"], self.button_text)
        self.assertTrue(post["author_verified"])
        self.assertEqual(post["published_at"], self.published)
        self.assertEqual(post["url"], "https://x.com/thsottiaux/status/2134162240869916889")
        self.assertEqual(tibo.extract_reset_event(post)["kind"], "tease")
        raw.update(raw_text={"text": None}, created_timestamp=None)
        post, = tibo.parse_fxembed_feed(payload)
        self.assertEqual((post["text"], post["published_at"]), (self.noise, self.published - 86400))
        del raw["created_at"]
        post, = tibo.parse_fxembed_feed(payload)
        self.assertEqual(post["published_at"], tibo._snowflake_timestamp(post["id"]))

    def test_only_trusted_permalink_hosts_authenticate_posts(self):
        for base in ("https://evil.test", "https://x.com.evil.test", "https://x.com@evil.test", "ftp://x.com",
                     "//twitter.com", "https://twitter.com/?target="):
            row = self.post("Weekly reset in 2 hours", author_handle=None, url=base + "/thsottiaux/status/1")
            self.assertFalse(tibo.parse_json_feed(json.dumps([row]))[0]["author_verified"], base)
        for host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "nitter.net", "nitter.poast.org", "xcancel.com"):
            row = self.post(self.noise, author_handle=None, url=f"http://{host}/thsottiaux/status/1")
            self.assertTrue(tibo.parse_json_feed(json.dumps([row]))[0]["author_verified"], host)

    def test_cross_source_dismissal_follows_text_and_time_not_new_ids(self):
        self.feed.return_value = json.dumps({"feed": [self.mirror(text="Polishing my reset button")]})
        signal = self.mon.get_status(force=True)["tease_signal"]
        self.mon.dismiss(signal["id"])
        fp = {"published_at": self.published, "hash": sha256(b"polishing my reset button").hexdigest()[:16]}
        self.assertEqual(json.loads(self.path.read_text())["dismissed_fingerprints"], [fp])
        self.reload()
        self.clock.return_value += 60
        item = self.mirror(self.eurosky, text="POLISHING  my reset button", createdAt=self.clock.return_value)
        self.feed.return_value = json.dumps({"feed": [item]})
        signal = self.mon.get_status(force=True)["tease_signal"]
        self.assertEqual(signal["id"], "bsky:eurosky:r_1-a")
        self.assertTrue(signal["dismissed"])
        self.reload()
        self.clock.return_value += 60
        text = "Tibo @thsottiaux\nPolishing my RESET button"
        signal = self.refresh(self.post(text, "2136000000000000000", published_at=self.clock.return_value))["tease_signal"]
        self.assertEqual(signal["id"], "2136000000000000000")
        self.assertTrue(signal["dismissed"])
        self.clock.return_value += 1
        self.assertFalse(self.refresh(self.post(text, "4", published_at=self.clock.return_value))["tease_signal"]["dismissed"])

    def test_cross_source_plan_dismissal_survives_feed_eviction_and_cache_merge(self):
        plan = self.post("Weekly reset in 2 hours", "bsky:selfhosted:abc")
        self.refresh(plan)
        self.refresh(self.post(self.noise, "3"))
        self.mon.dismiss(plan["id"])
        cache = json.loads(self.path.read_text())
        cache["dismissed_ids"] = ["elsewhere"]
        cache["dismissed_fingerprints"] = [tibo._post_fingerprint(self.post(self.noise))]
        self.path.write_text(json.dumps(cache))
        self.mon.dismiss("unrelated")
        cache = json.loads(self.path.read_text())
        self.assertEqual(len(cache["dismissed_fingerprints"]), 2)
        self.reload()
        self.clock.return_value += 10
        status = self.refresh(self.post(plan["text"], "2136000000000000000", published_at=self.clock.return_value))
        self.assertTrue(status["active_plan"]["dismissed"])
        self.assertTrue(status["latest_reset_post"]["dismissed"])
        self.assertFalse(status["has_alert"])

    def test_mixed_revision_tie_cannot_resurrect_tease(self):
        x, mirror = "2136000000000000000", "bsky:selfhosted:r_1-a"
        for stopping in ("Weekly reset cancelled", "We just reset weekly limits", "Weekly reset in 2 hours"):
            for tease_id, stop_id in ((mirror, x), (x, mirror)):
                with self.subTest(stopping=stopping, tease_id=tease_id):
                    self.path = self.root / f"tie-{stopping}-{stop_id == x}.json"
                    self.reload()
                    tease = self.post("Testing my reset button", tease_id)
                    stop = self.post(stopping, stop_id)
                    self.assertIsNotNone(self.refresh(tease)["tease_signal"])
                    peer = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
                    self.assertIsNone(self.refresh(stop)["tease_signal"])
                    self.assertIsNone(peer.dismiss("other")["tease_signal"])
                    self.reload()
                    self.assertIsNone(self.refresh(tease)["tease_signal"])
                    cache = json.loads(self.path.read_text())
                    self.assertEqual(cache["tease_revision"], [self.published, stop_id.zfill(20)])
                    self.assertEqual(cache["plan_revision"], cache["tease_revision"])
        self.assertGreater(tibo._cmp_revision([1, "bsky:z"], [1, "bsky:a"]), 0)
        self.assertLess(tibo._cmp_revision([1, "9".zfill(20)], [1, "10".zfill(20)]), 0)
        self.assertEqual(tibo._cmp_revision([1, "１２"], [1, "10"]), 0)

    def test_same_second_mirror_plan_cannot_undo_x_cancellation_or_completion(self):
        plan = self.post("Weekly reset in 2 hours", "bsky:selfhosted:r_1-a")
        for i, text in enumerate(("Weekly reset cancelled", "We just reset weekly limits")):
            with self.subTest(text=text):
                self.path = self.root / f"revoked-{i}.json"
                self.reload()
                self.assertTrue(self.refresh(plan)["has_alert"])
                peer = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
                stop = self.post(text, "2136000000000000000")
                self.assertIsNone(self.refresh(stop)["active_plan"])
                self.assertIsNone(peer.dismiss("other")["active_plan"])
                self.reload()
                self.assertIsNone(self.refresh(plan)["active_plan"])
                self.assertIsNone(self.refresh(stop, plan)["active_plan"])

    def incident(self, inc_id="inc_1", **overrides):
        return {"id": inc_id, "name": "Codex degraded performance", "status": "investigating", "impact": "major",
                "created_at": self.published - 60, "resolved_at": None, **overrides}

    def test_status_filters_deduplicates_and_validates_links_and_times(self):
        for body in ("not JSON", "[]", "{}", '{"incidents": {}}'):
            with self.assertRaises(ValueError):
                tibo.parse_openai_status_incidents(body)
        boundary = self.published - 48 * 3600
        good_link = "https://status.openai.com/incidents/work"
        work = self.incident("work", name="Service disruption", components=[{"name": "ChatGPT Work"}],
                             shortlink=good_link, created_at="2026-12-01T06:12:30Z")
        rows = [
            self.incident("api", name="High API quota and rate-limit errors"),
            self.incident("support", name="ChatGPT support delays"), self.incident("other", name="ChatGPT profiles"),
            self.incident("spoof", name="Codexyz"), self.incident("../bad"), self.incident("missing", created_at=None),
            self.incident("future", created_at=self.published + 301), self.incident("invalid", resolved_at="oops"),
            self.incident("invalid-time", resolved_at=self.published + 301), None,
            self.incident("codex", shortlink="https://status.openai.com.evil.test/steal"), work, work,
            self.incident("plus", name="ChatGPT Plus outage", created_at=self.published - 120),
            self.incident("quota", name="ChatGPT errors", incident_updates=[{"body": "Usage limits impacted"}],
                          created_at=self.published + 300),
            self.incident("resolved", name="Login failure", incident_updates=[{"body": "Codex also affected"}],
                          status="resolved", created_at=boundary - 500, resolved_at=boundary),
            self.incident("stale", status="resolved", created_at=boundary - 1),
            self.incident("post", status="postmortem", created_at=self.published - 100),
            self.incident("ended", status="monitoring", resolved_at=self.published - 1),
            self.incident("future-end", status="resolved", resolved_at=self.published + 1),
            self.incident("work", status="resolved"),
        ]
        result = tibo.parse_openai_status_incidents(json.dumps({"incidents": rows}), now=self.published)
        active, recent = result["active_incidents"], result["recent_incidents"]
        self.assertEqual([r["id"] for r in active], ["quota", "work", "codex", "plus"])
        self.assertEqual([r["id"] for r in recent], ["ended", "post", "resolved"])
        self.assertEqual(active[1]["url"], good_link)
        self.assertEqual(active[1]["created_at"], self.published - 30)
        self.assertEqual(active[2]["url"], "https://status.openai.com/incidents/codex")
        self.assertEqual(recent[-1]["resolved_iso"], tibo._iso(boundary))
        self.assertEqual(set(active[0]), {"id", "name", "status", "impact", "created_at", "created_iso",
                                          "resolved_at", "resolved_iso", "url"})
        many = [self.incident(f"{status}-{i}", created_at=self.published - i, status=status)
                for status in ("investigating", "resolved") for i in reversed(range(10))]
        for group in tibo.parse_openai_status_incidents(json.dumps({"incidents": many})).values():
            self.assertEqual([row["created_at"] for row in group], [self.published - i for i in range(5)])

    def test_reset_advisory_levels_factors_and_non_alert_contract(self):
        for index, (text, impact, resolved, expected) in enumerate((
            (self.noise, "none", False, "none"), (self.noise, "minor", False, "low"),
            (self.noise, "major", False, "medium"), (self.noise, "critical", False, "medium"),
            (self.noise, "minor", True, "low"), (self.noise, "major", True, "low"),
            (self.button_text, "none", False, "medium"), (self.button_text, "minor", False, "high"),
            (self.button_text, "major", False, "high"), (self.button_text, "minor", True, "high"),
            ("Weekly reset tomorrow", "none", False, "high"), ("Global reset in 3 hours", "minor", False, "confirmed"),
        )):
            with self.subTest(impact=impact, resolved=resolved, expected=expected):
                incident = self.incident(impact=impact, status="resolved" if resolved else "investigating")
                fetch = mock.Mock(return_value=json.dumps({"incidents": [incident]}))
                self.mon = tibo.TiboResetMonitor(self.root / f"level-{index}.json", fetcher=self.feed, status_fetcher=fetch)
                status = self.refresh(self.post(text))
                advisory = status["reset_advisory"]
                self.assertEqual(advisory["level"], expected)
                self.assertEqual(advisory["basis"], "multi_signal")
                self.assertTrue(advisory["status_ok"])
                self.assertEqual(advisory["status_checked_at"], self.published)
                self.assertEqual(advisory["active_incident_count"], int(not resolved))
                self.assertEqual(advisory["recent_incident_count"], int(resolved))
                self.assertEqual(bool(advisory["latest_incident"]), impact != "none")
                self.assertEqual(len(advisory["factors"]), int(text != self.noise) + int(impact != "none"))
                for factor in advisory["factors"]:
                    self.assertEqual(set(factor), {"kind", "weight", "title", "url", "at"})
                    self.assertIn(factor["title"], (text, incident["name"]))
                self.assertEqual(status["has_alert"], expected == "confirmed")
                disabled = self.mon.get_status(enabled=False, force=True)
                self.assertEqual(disabled.keys(), status.keys())
                self.assertFalse(disabled["has_alert"])
                self.assertEqual(disabled["reset_advisory"], advisory)
                self.assertEqual(status["prediction_basis"], "disabled")
                self.assertFalse(status["prediction_overdue"])
                for key in ("avg_interval_days", "predicted_next_reset_at", "predicted_next_reset_iso"):
                    self.assertIsNone(status[key])
                fetch.assert_called_once()

    def test_advisory_rechecks_freshness_window_and_latest_contributing_incident(self):
        boundary = self.published - 48 * 3600
        rows = [self.incident("info", impact="none", created_at=self.published), self.incident("active"),
                self.incident("recent", status="resolved", created_at=boundary - 100, resolved_at=self.published - 1),
                self.incident("edge", status="resolved", created_at=boundary)]
        fetch = mock.Mock(return_value=json.dumps({"incidents": rows}))
        self.mon = tibo.TiboResetMonitor(self.path, fetcher=self.feed, status_fetcher=fetch)
        advisory = self.refresh(self.post(self.noise))["reset_advisory"]
        self.assertEqual(advisory["latest_incident"]["id"], "active")
        self.assertEqual(advisory["recent_incident_count"], 2)
        self.clock.return_value += 1
        self.reload()
        self.assertEqual(self.mon.get_status()["reset_advisory"]["recent_incident_count"], 1)
        # A reset exactly at the active incident's creation suppresses it, not the later resolution.
        status = self.refresh(self.post("We just reset weekly limits", published_at=self.published - 60))
        advisory = status["reset_advisory"]
        self.assertEqual(advisory["level"], "low")
        self.assertEqual(advisory["latest_incident"]["id"], "recent")
        self.assertEqual(advisory["factors"][0]["at"], self.published - 1)
        status = self.refresh(self.post("We just reset weekly limits", "2"))
        self.assertEqual(status["reset_advisory"]["level"], "none")
        self.assertIsNone(status["reset_advisory"]["latest_incident"])
        fetch.assert_called_once()

    def test_stale_future_or_failed_status_cannot_elevate_advisory_or_break_feed(self):
        fetch = mock.Mock(return_value=json.dumps({"incidents": [self.incident()]}))
        self.mon = tibo.TiboResetMonitor(self.path, fetcher=self.feed, status_fetcher=fetch)
        self.assertEqual(self.refresh(self.post(self.noise))["reset_advisory"]["level"], "medium")
        for age, fresh in ((-1, False), (6 * 3600, True), (6 * 3600 + 1, False)):
            self.clock.return_value = self.published + age
            advisory = self.mon.get_status(enabled=False)["reset_advisory"]
            self.assertEqual(advisory["status_ok"], fresh)
            self.assertEqual(advisory["level"], "medium" if fresh else "none")
        self.assertEqual(self.refresh(self.post(self.button_text))["reset_advisory"]["level"], "high")
        self.clock.return_value += 1
        fetch.side_effect = Exception("status unavailable")
        status = self.refresh(self.post(self.button_text))
        self.assertTrue(status["ok"])
        self.assertIsNone(status["error"])
        self.assertFalse(status["reset_advisory"]["status_ok"])
        self.assertEqual(status["reset_advisory"]["level"], "medium")
        self.assertIsNone(status["reset_advisory"]["latest_incident"])
        context = json.loads(self.path.read_text())["status_context"]
        self.assertEqual(context["checked_at"], self.clock.return_value)
        self.assertEqual(context["error"], "status unavailable")
        self.reload()
        self.assertFalse(self.mon.get_status()["reset_advisory"]["status_ok"])

    def test_status_disk_wins_on_concurrent_refresh_and_transaction_ties(self):
        self.feed.return_value = json.dumps([self.post(self.noise)])
        peer_fetch = mock.Mock(return_value=json.dumps({"incidents": [self.incident("peer")]}))
        peer = tibo.TiboResetMonitor(self.path, fetcher=self.feed, status_fetcher=peer_fetch)

        def concurrent_fetch(url, timeout):
            # Another writer commits while this status request is in flight, outside the lock.
            peer.get_status(force=True)
            return json.dumps({"incidents": [self.incident("late")]})

        self.mon = tibo.TiboResetMonitor(self.path, fetcher=self.feed, status_fetcher=concurrent_fetch)
        status = self.mon.get_status(force=True)
        self.assertEqual(status["reset_advisory"]["latest_incident"]["id"], "peer")
        self.mon._state["status_context"]["active_incidents"][0]["id"] = "local"
        self.assertEqual(self.mon.dismiss("x")["reset_advisory"]["latest_incident"]["id"], "peer")
        self.clock.return_value += 1
        self.mon._state["status_context"]["checked_at"] = self.clock.return_value
        self.mon._state["status_context"]["active_incidents"][0]["id"] = "newer"
        self.mon.dismiss("y")
        self.assertEqual(peer.get_status()["reset_advisory"]["latest_incident"]["id"], "newer")

    def test_legacy_v2_and_invalid_status_context_do_not_break_cached_plan(self):
        self.refresh(self.post("Global reset in 3 hours"))
        cache = json.loads(self.path.read_text())
        del cache["dismissed_fingerprints"], cache["status_context"]
        for context in (None, {"ok": "yes", "checked_at": []},
                        {"ok": True, "checked_at": self.published, "active_incidents": {}, "recent_incidents": []},
                        {"ok": True, "checked_at": self.published, "active_incidents": [None, {"id": []}],
                         "recent_incidents": [{"resolved_at": "bad"}]}):
            if context is not None:
                cache["status_context"] = context
            self.path.write_text(json.dumps(cache))
            self.reload()
            status = self.mon.get_status()
            self.assertTrue(status["has_alert"])
            self.assertEqual(status["reset_advisory"]["level"], "confirmed")
            self.assertIsNone(status["reset_advisory"]["latest_incident"])

    def test_default_feed_order_limits_and_status_fetcher_isolation(self):
        prefix = "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor=did%3Aplc%3A"
        self.assertEqual(tibo.DEFAULT_FEED_URLS[:3], (
            prefix + "rcaom2u2hfsm3aqab5dfvhxs&limit=25", prefix + "rcelwndiefenpjvnm6uood4t&limit=25",
            "https://api.fxtwitter.com/2/profile/id:1953337039510003712/statuses?count=25",
        ))
        with mock.patch.dict(os.environ, {"CODEX_TIBO_FEED_URLS": "", "CODEX_OPENAI_STATUS_URL": ""}), \
                mock.patch.object(tibo, "_default_http_get") as http:
            self.reload()
            status = self.refresh(*(self.post(self.noise, str(i)) for i in range(30)))
            self.assertEqual(status["scanned_recent_count"], 25)
            self.feed.assert_called_once_with(tibo.DEFAULT_FEED_URLS[0], 8.0)
            self.assertFalse(status["reset_advisory"]["status_ok"])
            http.assert_not_called()
            http.side_effect = [self.feed.return_value, '{"incidents": []}']
            prod = tibo.TiboResetMonitor(self.path)
            self.assertTrue(prod.get_status(force=True)["reset_advisory"]["status_ok"])
            http.assert_called_with("https://status.openai.com/api/v2/incidents.json", timeout_sec=8.0, max_bytes=2 * 1024 * 1024)
            os.environ["CODEX_OPENAI_STATUS_URL"] = "  https://test/status  "
            self.assertEqual(prod._resolve_status_url(), "https://test/status")
            custom = tibo.TiboResetMonitor(self.path, fetcher=self.feed, status_url="https://override/status")
            self.assertEqual(custom._resolve_status_url(), "https://override/status")

    def test_three_source_same_second_replay_cannot_resurrect_cancelled_plan(self):
        # X numeric cancel -> eurosky mirror cancel -> selfhosted mirror stale schedule at the same second.
        x_cancel = self.post("Weekly reset cancelled", "2134162240869916889", published_at=self.published)
        eurosky_cancel = self.mirror(
            did=self.eurosky,
            rkey="3n5esyu44bo2j",
            text="Weekly reset cancelled",
            createdAt=tibo._iso(self.published),
        )
        selfhosted_plan = self.mirror(
            did=self.selfhosted,
            rkey="45lfxqnj2vm22",
            text="Global reset in 2 hours",
            createdAt=tibo._iso(self.published),
        )
        self.assertIsNone(self.refresh(x_cancel)["active_plan"])
        self.feed.return_value = json.dumps({"feed": [eurosky_cancel]})
        self.assertIsNone(self.mon.get_status(force=True)["active_plan"])
        self.feed.return_value = json.dumps({"feed": [selfhosted_plan]})
        after = self.mon.get_status(force=True)
        self.assertIsNone(after["active_plan"])
        self.assertFalse(after["has_alert"])
        self.assertEqual(
            json.loads(self.path.read_text())["plan_revision"],
            [self.published, "2134162240869916889".zfill(20)],
        )
        self.assertEqual(
            tibo._cmp_revision([self.published, "bsky:selfhosted:45lfxqnj2vm22"], [self.published, "bsky:eurosky:3n5esyu44bo2j"]),
            0,
        )

        # Reverse order: X numeric plan -> same-second eurosky mirror cancel -> selfhosted replay with canonical X link.
        self.path = self.root / "reverse-replay.json"
        self.reload()
        pid = str((self.published * 1000 - 1288834974657) << 22)
        x_plan = self.post("Global reset in 2 hours", pid, published_at=self.published)
        self.assertTrue(self.refresh(x_plan)["has_alert"])
        self.feed.return_value = json.dumps({"feed": [eurosky_cancel]})
        self.assertIsNone(self.mon.get_status(force=True)["active_plan"])
        selfhosted_canonical = self.mirror(
            did=self.selfhosted,
            rkey="45lfxqnj2vm22",
            text="Global reset in 2 hours",
            createdAt=tibo._iso(self.published),
            embed={"external": {"uri": f"https://x.com/thsottiaux/status/{pid}"}},
        )
        self.feed.return_value = json.dumps({"feed": [selfhosted_canonical]})
        replayed = self.mon.get_status(force=True)
        self.assertIsNone(replayed["active_plan"])
        self.assertFalse(replayed["has_alert"])

    def test_legacy_v2_dismissal_backfill_and_late_cross_instance_dismiss_survive_source_switch(self):
        # 1. Legacy v2 cache with dismissed_ids but no dismissed_fingerprints migrates cleanly on load.
        x_plan = self.post("Global reset in 3 hours", "2134162240869916889", published_at=self.published)
        self.refresh(x_plan)
        self.mon.dismiss("2134162240869916889")
        cache = json.loads(self.path.read_text())
        del cache["dismissed_fingerprints"]
        self.path.write_text(json.dumps(cache))
        self.reload()
        self.clock.return_value = self.published + 20
        bsky_copy = self.mirror(
            did=self.selfhosted,
            rkey="45lfxqnj2vm22",
            text="Global reset in 3 hours",
            createdAt=tibo._iso(self.published + 10),
        )
        self.feed.return_value = json.dumps({"feed": [bsky_copy]})
        upgraded = self.mon.get_status(force=True)
        self.assertFalse(upgraded["has_alert"])
        self.assertTrue(upgraded["active_plan"]["dismissed"])

        # 2. Peer switches source first; local instance clicks dismiss on the previous X ID -> stays dismissed.
        self.path = self.root / "late-dismiss.json"
        self.reload()
        self.clock.return_value = self.published
        self.refresh(x_plan)
        peer = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
        self.clock.return_value = self.published + 20
        self.feed.return_value = json.dumps({"feed": [bsky_copy]})
        self.assertTrue(peer.get_status(force=True)["has_alert"])
        after_late_dismiss = self.mon.dismiss("2134162240869916889")
        self.assertFalse(after_late_dismiss["has_alert"])
        self.assertTrue(after_late_dismiss["active_plan"]["dismissed"])
        self.assertFalse(peer.get_status()["has_alert"])

    def test_cross_second_slow_status_refresh_preserves_newer_feed_and_official_reset(self):
        # Instance A fetches old feed at T, waits for status; Instance B commits newer completion at T+1.
        self.clock.return_value = self.published
        old_feed = mock.Mock(return_value=json.dumps([self.post(self.noise, "1", published_at=self.published)]))
        new_done = self.post("We have reset weekly limits", "2", published_at=self.published + 1)
        peer_feed = mock.Mock(return_value=json.dumps([new_done]))
        peer_status = mock.Mock(return_value=json.dumps({"incidents": [self.incident("inc-before", created_at=self.published - 600)]}))
        peer = tibo.TiboResetMonitor(self.path, fetcher=peer_feed, status_fetcher=peer_status)

        def slow_status(url, timeout):
            self.clock.return_value = self.published + 1
            peer.get_status(force=True)
            return json.dumps({"incidents": [self.incident("inc-before", created_at=self.published - 600)]})

        slow = tibo.TiboResetMonitor(self.path, fetcher=old_feed, status_fetcher=slow_status)
        status = slow.get_status(force=True)
        self.assertIsNotNone(status["last_official_reset"])
        self.assertEqual(status["last_official_reset"]["id"], "2")
        self.assertEqual(status["last_reset_at"], self.published + 1)
        self.assertEqual(status["reset_advisory"]["level"], "none")
        self.assertIsNone(status["reset_advisory"]["latest_incident"])
        cache = json.loads(self.path.read_text())
        self.assertEqual(cache["checked_at"], self.published + 1)
        self.assertEqual([p["id"] for p in cache["posts"]], ["2"])

        # Slow status request crossing a cached plan's deadline must still promote the plan to last_official_reset.
        self.path = self.root / "slow-expiry-promote.json"
        self.clock.return_value = self.published
        plan_post = self.post("Global reset in 2 hours", "77", published_at=self.published)
        plan_feed = mock.Mock(return_value=json.dumps([plan_post]))
        self.mon = tibo.TiboResetMonitor(self.path, fetcher=plan_feed)
        sched = self.mon.get_status(force=True)["active_plan"]["scheduled_at"]
        self.clock.return_value = sched - 1

        def cross_deadline_status(url, timeout):
            self.clock.return_value = sched + 1
            return json.dumps({"incidents": []})

        crossing = tibo.TiboResetMonitor(self.path, fetcher=plan_feed, status_fetcher=cross_deadline_status)
        promoted = crossing.get_status(force=True)
        self.assertIsNone(promoted["active_plan"])
        self.assertIsNotNone(promoted["last_official_reset"])
        self.assertEqual(promoted["last_official_reset"]["reset_at"], sched)
        self.assertEqual(promoted["last_reset_at"], sched)

    def test_incident_with_resolved_before_created_is_rejected(self):
        bad = self.incident(
            "bad-order",
            status="resolved",
            created_at=self.published - 100,
            resolved_at=self.published - 200,
        )
        parsed = tibo.parse_openai_status_incidents(json.dumps({"incidents": [bad]}), now=self.published)
        self.assertEqual(parsed, {"active_incidents": [], "recent_incidents": []})
        filtered = tibo._filter_incidents([], [
            {"id": "cached-bad", "name": "Codex", "status": "resolved", "impact": "major",
             "url": "https://status.openai.com/incidents/cached-bad",
             "created_at": self.published - 100, "resolved_at": self.published - 200},
        ], now=self.published)
        self.assertEqual(filtered, {"active_incidents": [], "recent_incidents": []})

    def test_sound_button_tease_across_feeds_and_dismissal(self):
        text = self.button_text
        self.assertEqual(tibo.classify_reset_post(text), [])
        for pid, body in (
            ("1", json.dumps([self.post(text)])),
            ("2", f"<rss><channel><item><description>{text}</description><pubDate>{self.published}</pubDate>"
                  "<link>https://nitter.net/thsottiaux/status/2</link></item></channel></rss>"),
            ("3", f"[0s](https://x.com/thsottiaux/status/3) {text}"),
        ):
            with self.subTest(pid=pid):
                self.feed.return_value = body
                status = self.mon.get_status(force=True)
                self.assertEqual(status["plan_status"], "teased")
                self.assertEqual(status["tibo_says"], "teased")
                signal = status["tease_signal"]
                self.assertEqual((signal["id"], signal["text"]), (pid, text))
                self.assertEqual((signal["kind"], signal["scope"]), ("tease", "global"))
                self.assertIn("reset button", signal["evidence"])
                # The RSS and Markdown copies inherit the first feed's dismissal.
                self.assertEqual(signal["dismissed"], pid != "1")
                self.assertEqual(signal["time_precision"], "unknown")
                for key in ("scheduled_at", "scheduled_iso", "source_timezone", "time_phrase"):
                    self.assertIsNone(signal[key])
                self.assertFalse(status["has_alert"])
                self.assertFalse(status["has_recent_reset"])
                self.assertEqual(status["recent_reset_posts"], [])
                for key in ("active_plan", "unconfirmed_plan", "latest_reset_post", "last_official_reset", "last_reset_at"):
                    self.assertIsNone(status[key])
                disabled = self.mon.get_status(enabled=False)
                self.assertEqual(status.keys(), disabled.keys())
                self.assertEqual(disabled["plan_status"], "disabled")
                self.assertEqual(disabled["tease_signal"], signal)
                self.assertTrue(self.mon.dismiss(pid)["tease_signal"]["dismissed"])
                self.reload()
                self.assertTrue(self.mon.get_status()["tease_signal"]["dismissed"])

    def test_button_intent_requires_explicit_action_and_timing(self):
        for text in (
            "Ready to hit my reset button tomorrow", "Testing my reset button in 5 hours",
            "My reset button right now", "Thinking about pressing the reset button at 5pm PT",
            "Game dev sounds are fun, generating one for my reset button right now",
            "Tempted to hit the reset button", "Finger on that reset button",
        ):
            with self.subTest(text=text):
                event = tibo.extract_reset_event(self.post(text))
                self.assertEqual((event["kind"], event["scope"]), ("tease", "global"))
                self.assertIsNone(event["scheduled_at"])
                self.assertIsNone(event["time_phrase"])
                self.assertFalse(tibo.classify_reset_post(text))
        for text, iso in (
            ("I will hit the reset button at 5pm PT", "2026-12-02T01:00:00+00:00"),
            ("We’ll be pressing my reset button in 5 hours", "2026-12-01T11:13:00+00:00"),
            ("Going to trigger the reset button tomorrow", None),
        ):
            with self.subTest(text=text):
                event = tibo.extract_reset_event(self.post(text))
                self.assertEqual((event["kind"], event["scope"]), ("scheduled", "global"))
                self.assertEqual(event["scheduled_iso"], iso)
                self.assertTrue(tibo.classify_reset_post(text))
        for text in ("I just pressed the reset button", "We already hit my reset button", "I've clicked the reset button",
                     "Reset button has been triggered", "The reset button was just slammed!"):
            with self.subTest(text=text):
                event = tibo.extract_reset_event(self.post(text))
                self.assertEqual((event["kind"], event["scope"]), ("completed", "global"))
                self.assertTrue(tibo.classify_reset_post(text))
        for text in ("Hit the reset button!", "I hit my reset button tomorrow", "I just hit my reset button?",
                     "If I pressed the reset button", "Pressing my reset button", "I might hit my reset button at 5pm"):
            with self.subTest(text=text):
                self.assertFalse(tibo.classify_reset_post(text))
        for cue in ("in 5 hours", "at 10am UTC"):
            event = tibo.extract_reset_event(self.post("I hit my reset button " + cue))
            self.assertNotEqual(event["kind"], "completed")

    def test_button_exclusions_and_negations_never_revoke_a_plan(self):
        plan = self.refresh(self.post("Weekly reset in 2 hours"))["active_plan"]
        excluded = [
            "Reset button", "The reset button right now", "I added a reset button to the game",
            "In my game, I just pressed the reset button.", "No reset buttons were pressed.",
            "Factory reset button", "Testing the UI reset button", "I hit the reset button on my router",
            "Shipping the reset button for testing", "I didn't press my reset button", "Haven't hit my reset button yet",
            "Hasn’t pressed the reset button", "Not pressing my reset button", "Won't be pressing my reset button",
            "My reset button, not yet",
        ]
        excluded.extend(f"Testing my {scope} reset button right now" for scope in (
            "5h", "five-hour", "daily", "hourly", "monthly", "yearly", "24h", "1-day",
        ))
        for i, text in enumerate(excluded, 2):
            with self.subTest(text=text):
                post = self.post(text, str(i))
                self.assertEqual(tibo.extract_reset_event(post)["kind"], "irrelevant")
                status = self.refresh(post)
                self.assertEqual(status["active_plan"], plan)
                self.assertIsNone(status["tease_signal"])
        for text in ("No reset tomorrow", "Weekly reset cancelled"):
            self.assertEqual(tibo.extract_reset_event(self.post(text))["kind"], "cancelled")

    def test_button_clause_cannot_override_a_confirmed_reset(self):
        for text, kind in (("Weekly reset tomorrow", "scheduled"), ("Weekly reset tomorrow at 4pm PST", "scheduled"),
                           ("Weekly reset cancelled", "cancelled"), ("We just reset weekly limits", "completed")):
            with self.subTest(text=text):
                expected = tibo.extract_reset_event(self.post(text))
                self.assertEqual(expected["kind"], kind)
                for mixed in (
                    text + ". Polishing my reset button right now.",
                    text + ", and I'm polishing my reset button right now.",
                    "Testing my reset button right now... " + text,
                ):
                    self.assertEqual(tibo.extract_reset_event(self.post(mixed)), expected)
        # Leading time modifier before comma must stay attached to the announcement clause.
        leading = tibo.extract_reset_event(
            self.post("Tomorrow at 4pm PST, we reset weekly limits, and I'm polishing my reset button.")
        )
        self.assertEqual((leading["kind"], leading["scope"]), ("scheduled", "weekly"))
        self.assertEqual(leading["scheduled_iso"], "2026-12-02T00:00:00+00:00")

    def test_pre_tease_v2_cache_preserves_plan_and_rejects_older_teases(self):
        plan = self.refresh(self.post("Weekly reset in 2 hours", "10"))["active_plan"]
        cache = json.loads(self.path.read_text())
        del cache["tease_signal"], cache["tease_revision"]
        self.path.write_text(json.dumps(cache))
        self.reload()
        status = self.refresh(self.post("My reset button", "9"))
        self.assertEqual(status["active_plan"], plan)
        self.assertIsNone(status["tease_signal"])
        self.assertEqual(json.loads(self.path.read_text())["tease_revision"], [0, ""])
        # A local newer signal and its revision must survive an older disk snapshot together.
        self.refresh(self.post("My reset button", "11"))
        self.path.write_text(json.dumps(cache))
        self.assertEqual(self.mon.dismiss("11")["tease_signal"]["id"], "11")
        self.assertEqual(json.loads(self.path.read_text())["tease_revision"], [self.published, "11".zfill(20)])

    def test_tease_revision_is_independent_and_blocks_stale_mirrors(self):
        old = self.post("My reset button", "9")
        self.assertEqual(self.refresh(old)["plan_status"], "teased")
        peer = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
        # A delayed schedule is still actionable even when the tease is newer.
        status = self.refresh(self.post("Weekly reset in 2 hours", "8"))
        self.assertEqual(status["plan_status"], "scheduled")
        self.assertEqual(status["tease_signal"]["id"], "9")
        self.assertEqual(self.refresh(old)["active_plan"]["id"], "8")
        for pid, text in (("10", "Weekly reset tomorrow"), ("12", "No reset tomorrow"),
                          ("14", "I just pressed the reset button")):
            with self.subTest(text=text):
                self.assertIsNone(self.refresh(self.post(text, pid))["tease_signal"])
                self.assertIsNone(peer.dismiss("unrelated")["tease_signal"])
                cache = json.loads(self.path.read_text())
                self.assertEqual(cache["tease_revision"], [self.published, pid.zfill(20)])
                self.assertEqual(cache["plan_revision"], cache["tease_revision"])
                self.assertIsNone(self.refresh(old, self.post("My reset button", pid))["tease_signal"])
                old = self.post("My reset button", str(int(pid) + 1))
                status = self.refresh(old)
                self.assertEqual(peer.get_status()["tease_signal"]["id"], old["id"])
                if pid == "10":
                    self.assertEqual(status["plan_status"], "unconfirmed")
                    self.assertEqual(status["unconfirmed_plan"]["id"], pid)

    def test_tease_visibility_and_followup_windows(self):
        self.refresh(self.post("Polishing my reset button"))
        self.clock.return_value += 24 * 3600
        battery = self.post("My battery is back to 100%", "2", published_at=self.clock.return_value)
        battery_suffix = self.post("Back to 100% battery after charging.", "2b", published_at=self.clock.return_value)
        self.assertEqual(self.refresh(battery, battery_suffix)["plan_status"], "teased")
        # Stays visible across the full 48h signal window (e.g. 26.5h later) before expiring after 48h.
        self.clock.return_value = self.published + 26 * 3600 + 1800
        mid = self.refresh(self.post(self.noise, "3"))
        self.assertEqual(mid["plan_status"], "teased")
        self.assertEqual(mid["tease_signal"]["id"], "1")
        self.assertEqual(mid["reset_advisory"]["level"], "medium")
        self.reload()
        self.clock.return_value = self.published + 48 * 3600
        at_edge = self.mon.get_status()
        self.assertEqual(at_edge["plan_status"], "teased")
        status = self.refresh(self.post("Back to 100%.", "4", published_at=self.clock.return_value))
        self.assertEqual(status["last_official_reset"]["id"], "4")
        self.assertEqual(status["last_reset_at"], self.clock.return_value)
        self.assertIsNone(json.loads(self.path.read_text())["tease_signal"])

        # After 48h + 1s with no follow-up, both tease_signal and unconfirmed_plan expire cleanly.
        exp_path = self.root / "signal-48h-expiry.json"
        exp_mon = tibo.TiboResetMonitor(exp_path, fetcher=self.feed)
        self.clock.return_value = self.published
        self.feed.return_value = json.dumps([self.post("Polishing my reset button", "5", published_at=self.published)])
        self.assertEqual(exp_mon.get_status(force=True)["plan_status"], "teased")
        self.clock.return_value = self.published + 48 * 3600 + 1
        expired = exp_mon.get_status()
        self.assertEqual(expired["plan_status"], "quiet")
        self.assertIsNone(expired["tease_signal"])
        unconf_mon = tibo.TiboResetMonitor(self.root / "unconfirmed-48h-expiry.json", fetcher=self.feed)
        self.clock.return_value = self.published
        self.feed.return_value = json.dumps([self.post("Tomorrow, we reset again", "6", published_at=self.published)])
        self.assertEqual(unconf_mon.get_status(force=True)["plan_status"], "unconfirmed")
        self.clock.return_value = self.published + 30 * 3600
        self.assertEqual(unconf_mon.get_status()["plan_status"], "unconfirmed")
        self.clock.return_value = self.published + 48 * 3600 + 1
        self.assertIsNone(unconf_mon.get_status()["unconfirmed_plan"])

        # Delayed poll (>48h after tease) must still confirm a "Back to 100%." published within 48h,
        # matching fresh-cache behavior even if the tease was already pruned from disk cache.
        delayed_path = self.root / "delayed-followup.json"
        delayed = tibo.TiboResetMonitor(delayed_path, fetcher=self.feed)
        self.clock.return_value = self.published
        tease_post = self.post("Polishing my reset button", "10", published_at=self.published)
        self.feed.return_value = json.dumps([tease_post])
        self.assertEqual(delayed.get_status(force=True)["plan_status"], "teased")
        confirm_ts = self.published + 36 * 3600
        confirm_post = self.post("Back to 100%.", "11", published_at=confirm_ts)
        self.clock.return_value = self.published + 50 * 3600
        self.feed.return_value = json.dumps([confirm_post, tease_post])
        delayed_status = delayed.get_status(force=True)
        self.assertIsNotNone(delayed_status["last_official_reset"])
        self.assertEqual(delayed_status["last_official_reset"]["id"], "11")
        self.assertEqual(delayed_status["last_reset_at"], confirm_ts)
        self.assertIsNone(delayed_status["tease_signal"])

        # Compound Codex-scoped confirmations (e.g. "Codex limits are back to 100%.") must close active plans.
        scoped_path = self.root / "codex-limits-back-to-100.json"
        scoped = tibo.TiboResetMonitor(scoped_path, fetcher=self.feed)
        self.clock.return_value = self.published
        plan_post = self.post("Weekly reset in 2 hours", "20", published_at=self.published)
        self.feed.return_value = json.dumps([plan_post])
        self.assertEqual(scoped.get_status(force=True)["plan_status"], "scheduled")
        self.clock.return_value = self.published + 3600
        done_post = self.post("Codex limits are back to 100%.", "21", published_at=self.clock.return_value)
        self.feed.return_value = json.dumps([done_post, plan_post])
        done_status = scoped.get_status(force=True)
        self.assertIsNone(done_status["active_plan"])
        self.assertEqual(done_status["plan_status"], "quiet")
        self.assertEqual(done_status["last_official_reset"]["id"], "21")

    def test_cancelled_or_expired_tease_cannot_confirm_a_refill(self):
        for cancel in (True, False):
            with self.subTest(cancel=cancel):
                self.path = self.root / f"cancel-{cancel}.json"
                self.reload()
                self.clock.return_value = self.published
                tease = self.post("My reset button")
                self.refresh(tease)
                peer = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
                if cancel:
                    self.clock.return_value += 60
                    self.refresh(self.post("No reset tomorrow", "2", published_at=self.clock.return_value))
                else:
                    self.clock.return_value += 48 * 3600
                self.clock.return_value += 1
                confirmation = self.post("We're back to 100%.", "3", published_at=self.clock.return_value)
                self.assertIsNone(self.refresh(confirmation, tease)["last_official_reset"])
                peer.dismiss("unrelated")
                cache = json.loads(self.path.read_text())
                self.assertIsNone(cache["tease_signal"])
                self.assertEqual(cache["tease_revision"][0], self.published + (60 if cancel else 0))

    def test_tease_does_not_suppress_silent_reset(self):
        self.refresh(self.post("Testing my reset button right now"))
        self.observe(40)
        self.clock.return_value += 120
        event = self.observe(100)
        self.assertIsNotNone(event)
        status = self.mon.get_status(force=True)
        self.assertEqual(status["plan_status"], "inferred_reset")
        self.assertEqual(status["inferred_reset"], event)
        self.assertEqual(status["tease_signal"]["id"], "1")
        self.assertTrue(status["has_alert"])
        self.assertIsNone(status["last_official_reset"])

    def test_quoted_button_is_not_a_tibo_signal(self):
        quote = self.post("Polishing my reset button right now", "2", author_handle="other")
        for body in (
            json.dumps([self.post("Nice!", quoted_status=quote)]),
            f"[1h](https://x.com/thsottiaux/status/1) Nice!\nQuote\n[2h](https://x.com/other/status/2) {quote['text']}",
            f"[1h](https://x.com/thsottiaux/status/1) Nice!\n> @other: {quote['text']}",
            f"<rss><channel><item><link>https://nitter.net/thsottiaux/status/1</link><pubDate>{self.published}</pubDate>"
            f"<description><![CDATA[Nice! <blockquote>@other: {quote['text']}</blockquote>]]></description></item></channel></rss>",
        ):
            with self.subTest(body=body):
                self.feed.return_value = body
                status = self.mon.get_status(force=True)
                self.assertEqual(status["plan_status"], "quiet")
                self.assertIsNone(status["tease_signal"])

    def test_irrelevant_and_legacy_migration(self):
        noise = self.post(self.noise, "2106610099720720811")
        self.assertEqual(tibo.classify_reset_post(self.noise), [])
        self.assertEqual(tibo.extract_reset_event(noise)["kind"], "irrelevant")
        self.path.write_text(json.dumps({
            "checked_at": self.published, "ok": True, "posts": [noise],
            "last_known_reset": noise, "reset_history_timestamps": [self.published], "dismissed_ids": ["7"],
        }), encoding="utf-8")
        self.reload()
        status = self.mon.get_status()
        self.feed.assert_not_called()
        self.assertFalse(status["has_alert"])
        self.assertEqual(status["plan_status"], "quiet")
        self.assertEqual(status["poll_interval_hours"], 0.5)
        self.assertEqual(status["prediction_basis"], "disabled")
        self.assertFalse(status["prediction_overdue"])
        for key in ("last_reset_at", "last_reset_source", "predicted_next_reset_at",
                    "predicted_next_reset_iso", "avg_interval_days"):
            self.assertIsNone(status[key])
        cache = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(cache["schema_version"], 2)
        self.assertEqual(cache["dismissed_ids"], ["7"])
        self.assertIsNone(cache["last_known_reset"])
        self.assertFalse(cache.get("reset_history_timestamps"))

    def test_exact_approximate_and_unknown(self):
        for i, (text, precision, iso) in enumerate((
            ("Codex weekly reset will land at 6pm PST", "exact", "2026-12-02T02:00:00+00:00"),
            ("Global reset tomorrow around 4pm PST", "approximate", "2026-12-02T00:00:00+00:00"),
            ("Tomorrow, we reset again", "unknown", None),
            ("We will reset weekly limits by EOD", "unknown", None),
        )):
            with self.subTest(text=text):
                status = self.refresh(self.post(text, str(i)))
                self.assertEqual(status["has_alert"], bool(iso))
                self.assertEqual(status["plan_status"], "scheduled" if iso else "unconfirmed")
                self.assertEqual(status["plan_status"], status["tibo_says"])
                self.assertIsNone(status["unconfirmed_plan" if iso else "active_plan"])
                plan = status["active_plan"] or status["unconfirmed_plan"]
                self.assertEqual(plan["time_precision"], precision)
                self.assertEqual(plan["scheduled_iso"], iso)
                self.assertTrue(plan["time_phrase"])
                self.assertIsNone(status["last_reset_at"])
                if iso:
                    self.assertEqual(plan["source_timezone"], "PST")
                    self.assertTrue(tibo.classify_reset_post(text))

    def test_clock_forms_and_windows_fallback(self):
        for phrase, expected in (
            ("in 2 hours", "2026-12-01T08:13:00"),
            ("in 5 hours", "2026-12-01T11:13:00"),
            ("in 35 minutes", "2026-12-01T06:48:00"),
            ("today at 12:30 UTC", "2026-12-01T12:30:00"),
            ("tonight at 11pm PST", "2026-12-01T07:00:00"),
            ("Monday at 9am HKT", "2026-12-07T01:00:00"),
            ("2026-12-03T19:45:00+05:30", "2026-12-03T14:15:00"),
            ("Dec 4, 2026 at 12pm UTC-3", "2026-12-04T15:00:00"),
            ("tomorrow ~4pm PT", "2026-12-02T00:00:00"),
            ("July 4, 2027 at 4pm PT", "2027-07-04T23:00:00"),
        ):
            with self.subTest(phrase=phrase), mock.patch.object(tibo, "ZoneInfo", side_effect=tibo.ZoneInfoNotFoundError):
                event = tibo.extract_reset_event(self.post("Global reset " + phrase))
                self.assertEqual(event["scope"], "global")
                self.assertEqual(event["scheduled_iso"], expected + "+00:00")
                self.assertEqual(event["time_precision"], "approximate" if "~" in phrase else "exact")

    def test_fixed_zone_offsets(self):
        for zone, offset in {
            "PST": -8, "PDT": -7, "UTC": 0, "GMT": 0, "EST": -5, "EDT": -4, "CST": -6, "CDT": -5,
            "CET": 1, "CEST": 2, "JST": 9, "SGT": 8, "HKT": 8,
        }.items():
            with self.subTest(zone=zone):
                event = tibo.extract_reset_event(self.post(f"Weekly limits reset on 2026-12-04 at 12pm ({zone})"))
                self.assertEqual(event["kind"], "scheduled")
                self.assertEqual(event["source_timezone"], zone)
                self.assertEqual(event["scheduled_iso"], f"2026-12-04T{12 - offset:02d}:00:00+00:00")

    def test_excluded_posts(self):
        for text, kind in (
            ("Granting banked reset credits for weekly usage limits.", "banked_credit"),
            ("Either ship a new model or do a global reset at 6pm PST", "conditional"),
            ("No reset tomorrow at 6pm PST", "cancelled"),
            ("We are not doing a weekly reset at 6pm PST", "cancelled"),
            ("There will be no global rate limit reset at 6pm PST", "cancelled"),
            ("Codex will reset your password tomorrow at 6pm PST", "irrelevant"),
            ("Global reset at 6pm PST?", "conditional"),
            ("5-hour Codex limit reset tomorrow at 6pm PST", "scheduled"),
            ("Shipping a small UI typography tweak today.", "irrelevant"),
        ):
            with self.subTest(text=text):
                event = tibo.extract_reset_event(self.post(text))
                self.assertEqual(event["kind"], kind)
                if "5-hour" in text:
                    self.assertEqual(event["scope"], "five_hour")
                self.assertEqual(tibo.classify_reset_post(text), [])
                self.assertFalse(self.refresh(self.post(text))["has_alert"])

    def test_enjoy_reset_respects_future_timing_and_terse_schedules(self):
        for text, kind, scope in (
            ("Enjoy a full usage reset to start the year in style.", "completed", "global"),
            ("Enjoy your complete reset", "completed", "global"),
            ("Enjoy a fresh weekly reset at 5am UTC", "completed", "weekly"),
            ("Enjoy a full usage reset tomorrow", "scheduled", "global"),
            ("Enjoy the full reset at 7am UTC", "scheduled", "global"),
            ("Enjoy a Codex reset in 30 minutes", "scheduled", "global"),
            ("Enjoy a full reset that will be completed tomorrow", "scheduled", "global"),
            ("We are resetting weekly limits now", "completed", "weekly"),
            ("Tomorrow = factory reset", "irrelevant", "unknown"),
        ):
            with self.subTest(text=text):
                event = tibo.extract_reset_event(self.post(text))
                self.assertEqual((event["kind"], event["scope"]), (kind, scope))
        for text in ("Tomorrow = Reset", "Today=reset", "Reset = tonight", "Reset=Tomorrow"):
            with self.subTest(text=text):
                event = tibo.extract_reset_event(self.post(text))
                self.assertEqual((event["kind"], event["scope"], event["time_precision"]),
                                 ("scheduled", "global", "unknown"))
                self.assertIsNone(event["scheduled_at"])

    def test_cached_new_year_posts_reconcile_once_offline_and_preserve_history(self):
        dec27, dec28, dec29, jan1, first, second = [tibo._parse_timestamp(ts) for ts in (
            "2026-12-27T01:10:00Z", "2026-12-28T02:40:00Z", "2026-12-29T03:10:00Z",
            "2027-01-01T01:10:00Z", "2027-01-01T16:49:00Z", "2027-01-01T18:29:00Z",
        )]
        for account, before, at in (("dec28", dec28 - 600, dec28), ("dec29", dec29 - 600, dec29),
                                    ("A", jan1 - 60, first), ("B", jan1 - 3600, second)):
            due = at - self.published + 3 * 86400
            self.clock.return_value = before
            self.observe(30, account=account, due=due)
            self.clock.return_value = at
            self.observe(100, account=account, due=due)
        cache = json.loads(self.path.read_text())
        del cache["parser_revision"], cache["official_reset_history"]
        for raw in cache["inferred_resets"]:
            if raw["account_id"] != "A":
                del raw["prev_observed_at"]  # Legacy observations have no poll window.
        old = self.post("We just reset weekly limits", "27", published_at=dec27, author_verified=True,
                        reset_at=dec27, kind="completed", url="https://x.com/thsottiaux/status/27")
        posts = tibo.parse_json_feed(json.dumps([
            self.post("Enjoy a full usage reset to start the year in style.", "32", published_at=jan1),
            self.post("Tomorrow = Reset", "31", published_at=jan1 - 12 * 3600),
        ]))
        barrier = [jan1 + 60, "33".zfill(20)]
        cache.update(posts=posts, last_known_reset=old, checked_at=second, ok=False, source="cached mirror",
                     error="offline", dismissed_ids=["27"], dismissed_fingerprints=[tibo._post_fingerprint(old)],
                     plan_revision=barrier, tease_revision=barrier)
        self.path.write_text(json.dumps(cache))
        self.reload()
        with mock.patch.object(self.mon, "_record_posts", wraps=self.mon._record_posts) as record:
            status = self.mon.get_status()
            self.assertEqual(self.mon.get_status(), status)
            record.assert_called_once()
        self.feed.assert_not_called()
        self.assertFalse(status["has_alert"])
        self.assertIsNone(status["inferred_reset"])
        self.assertIsNone(status["unconfirmed_plan"])
        self.assertEqual(status["last_official_reset"]["reset_at"], jan1)
        self.assertEqual(status["last_inferred_reset"]["detected_at"], dec29)
        self.assertEqual((status["last_reset_at"], status["last_reset_iso"], status["last_reset_source"]),
                         (jan1, "2027-01-01T01:10:00+00:00", "official_post"))
        self.assertEqual([(r["reset_at"], r["source"], r["interval_hours_from_prev"]) for r in status["recent_resets"]], [
            (jan1, "official_post", 70.0), (dec29, "inferred_quota", 24.5),
            (dec28, "inferred_quota", 25.5), (dec27, "official_post", None),
        ])
        saved = json.loads(self.path.read_text())
        self.assertEqual((saved["schema_version"], saved["parser_revision"]), (2, 2))
        self.assertEqual([p["id"] for p in saved["official_reset_history"]], ["32", "27"])
        self.assertEqual(saved["last_known_reset"], saved["official_reset_history"][0])
        for key in ("posts", "checked_at", "ok", "source", "error", "dismissed_ids", "dismissed_fingerprints",
                    "plan_revision", "tease_revision"):
            self.assertEqual(saved[key], cache[key], key)
        self.reload()
        before = json.dumps(self.mon._state, sort_keys=True)
        self.assertEqual(self.mon._build_response(self.mon._state, enabled=True), status)
        self.assertEqual(json.dumps(self.mon._state, sort_keys=True), before)

    def test_cached_posts_reconcile_before_first_quota_dismiss_or_live_replacement(self):
        posts = tibo.parse_json_feed(json.dumps([self.post("Enjoy a full usage reset")]))
        for action in ("observe", "dismiss", "replace"):
            with self.subTest(action=action):
                self.path = self.root / f"{action}.json"
                self.path.write_text(json.dumps({
                    "schema_version": 2, "posts": posts, "parser_revision": 1,
                    "quota_baselines": {"A": {"observed_at": self.published - 60, "remaining_percent": 15,
                                             "resets_at": self.published + 3 * 86400}},
                }))
                self.reload()
                if action == "observe":
                    self.assertIsNone(self.observe(100))
                elif action == "dismiss":
                    self.assertTrue(self.mon.dismiss("1")["last_official_reset"]["dismissed"])
                else:
                    self.feed.return_value = json.dumps([self.post(self.noise, "2")])
                    self.assertEqual(self.mon._refresh_live()["posts"][0]["id"], "2")
                saved = json.loads(self.path.read_text())
                self.assertEqual(saved["parser_revision"], tibo.PARSER_REVISION)
                self.assertEqual(saved["last_known_reset"]["id"], "1")
                status = self.mon.get_status(force=False)
                self.assertIsNone(status["inferred_reset"])
                self.assertIsNone(status["last_inferred_reset"])

    def test_completion_supersedes_stale_peer_deadline_and_prefers_x_over_mirror(self):
        deadline = self.refresh(self.post("Global reset by 10am UTC"))["active_plan"]["scheduled_at"]
        self.clock.return_value = deadline + 60
        promoted, = self.mon.get_status(enabled=False)["recent_resets"]
        self.assertEqual((promoted["reset_at"], promoted["time_precision"], promoted["is_estimated_deadline"]),
                         (deadline, "approximate", True))
        stale = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
        done = deadline - 3600
        mirror = self.post("Tibo @thsottiaux WE JUST reset  weekly limits", "bsky:mirror:abc", published_at=done + 120)
        self.assertEqual(self.refresh(mirror)["last_reset_at"], done + 120)
        mirror_peer = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
        x = self.post("We just reset weekly limits", "2134413765903069224", published_at=done)
        self.refresh(x)
        for peer in (stale, mirror_peer):
            status = peer.dismiss("other")
            row, = status["recent_resets"]
            self.assertEqual((row["id"], row["reset_at"], row["is_estimated_deadline"]), (x["id"], done, False))
            self.assertEqual(status["last_official_reset"]["id"], row["id"])
            self.assertEqual(status["last_reset_at"], done)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved["official_reset_history"], [saved["last_known_reset"]])
        self.assertEqual(saved["last_known_reset"]["id"], x["id"])

    def test_official_history_age_verification_order_and_cap(self):
        now = self.published
        def entry(at, pid, **kwargs):
            return self.post(f"Reset just landed! {pid}", pid, published_at=at, reset_at=at,
                             author_verified=True, **kwargs)

        edge = now - tibo.OFFICIAL_RESET_HISTORY_MAX_AGE_SEC
        items = [entry(edge, "1"), entry(edge - 1, "2"), entry(now + 300, "3"), entry(now + 301, "4"),
                 {**entry(now, "5"), "author_verified": False}, {**entry(now, "6"), "reset_at": None}]
        canonicalize = self.mon._canonicalize_official_history
        self.assertEqual([p["id"] for p in canonicalize(items, now)], ["3", "1"])
        many = [entry(now - i * 3600, str(i)) for i in range(22)]
        self.assertEqual(canonicalize(many[::-1], now), many[:20])
        plan = entry(now - 12 * 3600, "plan", scheduled_at=now - 12 * 3600)
        plan["published_at"] -= 3600
        same = entry(plan["published_at"], "same")
        self.assertEqual(canonicalize([same, plan], now), [plan, same])
        self.assertEqual(canonicalize([plan, many[0]], now), [many[0]])
        late = entry(now + 1, "late")
        self.assertEqual(canonicalize([plan, late], now), [late, plan])

    def test_completed_is_history_only(self):
        text = "We have reset usage limits for all Codex users."
        self.assertTrue(tibo.classify_reset_post(text))
        self.assertTrue(tibo.classify_reset_post("We just rolled out a global Codex rate limit reset for Plus users!"))
        self.feed.return_value = f"""<rss><channel><item><title>{text}</title>
            <link>https://xcancel.com/thsottiaux/status/123</link>
            <pubDate>Tue, 01 Dec 2026 06:00:00 GMT</pubDate></item></channel></rss>"""
        status = self.mon.get_status()
        self.assertFalse(status["has_alert"])
        self.assertEqual(status["latest_reset_post"]["kind"], "completed")
        self.assertEqual(status["last_reset_url"], "https://x.com/thsottiaux/status/123")
        self.assertEqual(status["last_reset_source"], "official_post")
        self.assertEqual(status["last_reset_iso"], "2026-12-01T06:00:00+00:00")
        self.assertEqual(self.refresh(self.post(self.noise))["last_reset_text"], text)

    def test_plan_survives_lookback_dismissal_and_expires(self):
        status = self.refresh(self.post("Codex weekly reset in 48 hours"))
        self.assertTrue(status["has_alert"])
        self.assertFalse(self.mon.get_status(enabled=False)["has_alert"])
        self.clock.return_value += 25 * 3600
        self.reload()
        status = self.refresh(self.post(self.noise, "2"))
        self.assertEqual(status["scanned_recent_count"], 0)
        self.assertTrue(status["has_alert"])
        self.assertFalse(self.mon.dismiss("1")["has_alert"])
        self.reload()
        status = self.mon.get_status()
        self.assertTrue(status["active_plan"]["dismissed"])
        self.assertFalse(status["has_alert"])
        self.clock.return_value = status["active_plan"]["scheduled_at"]
        self.assertIsNone(self.mon.get_status()["active_plan"])

    def test_supersession_and_cancellation_survive_stale_mirror(self):
        self.clock.return_value += 60
        old = self.post("Global reset in 12 hours")
        update = self.post("Global reset in 8 hours", "2", published_at=self.published + 10)
        self.assertEqual(self.refresh(update, old)["active_plan"]["id"], "2")
        cancel = self.post("Weekly reset cancelled", "3", published_at=self.published + 20)
        self.assertIsNone(self.refresh(cancel)["active_plan"])
        self.reload()
        self.assertFalse(self.refresh(old, update)["has_alert"])

    def test_markdown_author_body_and_snowflake(self):
        pid = "2106610099720720811"
        url = "https://x.com/thsottiaux/status/" + pid
        text = "Global reset tomorrow at 6pm PST"
        posts = tibo.parse_feed_payload(
            f"[]({url}) Tibo @thsottiaux\n[·]({url}) {text}\n824 119 5.1K 466K *\n"
            f"[2h](https://x.com/ChatGPT/status/23) ChatGPT @ChatGPT {text}\n"
            f"[2h](https://x.com/thsottiaux/status/24) ChatGPT @ChatGPT 2h {text}\n"
        )
        self.assertEqual(len(posts), 3)
        self.assertTrue(posts[0]["author_verified"])
        self.assertTrue(posts[0]["text"].endswith(text))
        self.assertEqual(posts[0]["published_at"], ((int(pid) >> 22) + 1288834974657) // 1000)
        self.assertEqual(posts[1]["url"], "https://x.com/ChatGPT/status/23")
        for post in posts[1:]:
            self.assertFalse(post["author_verified"])
            self.assertEqual(post["author_handle"], "ChatGPT")
        status = self.refresh(*posts[1:], self.post(text, "12", published_at=None))
        self.assertFalse(status["has_alert"])
        self.assertEqual(status["scanned_recent_count"], 2)

    def test_other_feeds_check_author_and_fallback(self):
        pid = "2106610099720720811"
        text = "Global reset in 6 hours"
        tweet = {"id_str": pid, "full_text": text, "user": {"screen_name": "ChatGPT"}}
        data = {"props": {"pageProps": {"timeline": {"entries": [{"content": {"tweet": tweet}}]}}}}
        for body in (
            f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>',
            f"<feed><entry><title>{text}</title><link href='https://nitter.net/ChatGPT/status/{pid}'/></entry></feed>",
            json.dumps([tweet]),
        ):
            with self.subTest(body=body):
                post, = tibo.parse_feed_payload(body)
                self.assertFalse(post["author_verified"])
                self.assertEqual(post["url"], "https://x.com/ChatGPT/status/" + pid)
                self.assertIsNotNone(post["published_at"])
        self.assertFalse(self.refresh(self.post(text, author_handle=None))["has_alert"])

    def observe(self, remaining, *, account="A", due=3 * 86400, credits=1, manual=False):
        return self.mon.observe_quota(
            account_id=account, account_label="Work", observed_at=self.clock.return_value,
            secondary={"remaining_percent": remaining, "resets_at": self.published + due},
            reset_credits_available=credits, was_manual_reset_credit=manual,
        )

    def test_silent_reset_dismissal_and_history(self):
        self.assertIsNone(self.observe(45))
        self.reload()
        event = self.observe(100, due=7 * 86400)
        self.assertEqual(event, {
            "id": f"inferred:A:{self.published}", "kind": "inferred_from_quota",
            "account_id": "A", "account_label": "Work", "detected_at": self.published,
            "detected_iso": "2026-12-01T06:13:00+00:00",
            "prev_weekly_remaining_percent": 45, "curr_weekly_remaining_percent": 100,
            "prev_weekly_resets_at": self.published + 3 * 86400,
            "curr_weekly_resets_at": self.published + 7 * 86400,
            "hours_before_normal_reset": 72.0,
            "detection_basis": "quota_refill",
            "shifted_hours": 96.0,
            "prev_observed_at": self.published, "window_start_at": self.published,
            "latest_detected_at": self.published, "account_count": 1,
            "corroborated_accounts": [{
                "account_id": "A", "account_label": "Work", "detected_at": self.published,
                "detected_iso": "2026-12-01T06:13:00+00:00", "prev_observed_at": self.published,
                "prev_weekly_remaining_percent": 45, "curr_weekly_remaining_percent": 100,
                "hours_before_normal_reset": 72.0,
            }],
            "dismissed": False,
        })
        status = self.mon.get_status()
        self.assertTrue(status["has_alert"])
        self.assertEqual(status["plan_status"], "inferred_reset")
        self.assertEqual(status["inferred_reset"], event)
        self.assertEqual(status["last_reset_source"], "inferred_quota")
        self.assertEqual(status["last_reset_at"], self.published)
        self.assertFalse(self.mon.dismiss(event["id"])["has_alert"])
        self.reload()
        self.assertTrue(self.mon.get_status()["inferred_reset"]["dismissed"])
        self.clock.return_value += 86400
        status = self.mon.get_status()
        self.assertIsNone(status["inferred_reset"])
        self.assertTrue(status["last_inferred_reset"]["dismissed"])
        self.assertEqual(status["last_reset_iso"], event["detected_iso"])
        status = self.refresh(self.post("We have reset usage limits", published_at=self.clock.return_value))
        self.assertEqual(status["last_reset_source"], "official_post")

    def test_silent_reset_exclusions_and_thresholds(self):
        for account, initial, final, due_before, due_after, manual, credits in (
            ("expired", 45, 100, 0, 7 * 86400, False, 1),
            ("near", 45, 100, 3599, 7 * 86400, False, 1),
            ("manual", 45, 100, 7200, 7 * 86400, True, 1),
            ("spent", 45, 100, 7200, 7 * 86400, False, 0),
            ("too small same cycle", 98, 99.5, 7200, 7200, False, 1),
            ("promo same cycle", 20, 60, 7200, 7200, False, 1),
            ("minor same cycle", 88, 96, 7200, 7200, False, 1),
            ("already full same cycle", 99, 100, 7200, 7200, False, 1),
            ("small cycle jitter", 100, 100, 5 * 86400, 5 * 86400 + 7199, False, 1),
        ):
            with self.subTest(account=account):
                self.observe(initial, account=account, due=due_before)
                self.assertIsNone(
                    self.observe(final, account=account, due=due_after, manual=manual, credits=credits)
                )
        self.observe(30, account="A", due=3600)
        self.assertIsNone(self.observe(100, account="B"))
        self.assertIsNone(self.mon.get_status()["last_inferred_reset"])
        self.assertIsNotNone(self.observe(99.5, account="A", due=3600))

    def test_zero_usage_locked_cycle_shift_detected_and_floating_idle_ignored(self):
        # 1. Floating idle 100% account (resets_at tracks now + 7d):
        #    (a) hourly/multi-hour drift must NEVER trigger;
        #    (b) high-frequency 60s polling for 40 min followed by a 2.5h pause must STILL never confirm anchor or false-positive.
        t0 = self.clock.return_value
        for offset in (0, 3600, 4 * 3600, 8 * 3600):
            self.clock.return_value = t0 + offset
            ev = self.mon.observe_quota(
                account_id="idle-float", account_label="Idle", observed_at=self.clock.return_value,
                secondary={"remaining_percent": 100, "resets_at": self.clock.return_value + 7 * 86400, "window_minutes": 10080},
            )
            self.assertIsNone(ev)
        for minute in range(41):
            self.clock.return_value = t0 + minute * 60
            ev = self.mon.observe_quota(
                account_id="idle-hi-freq", account_label="IdleHF", observed_at=self.clock.return_value,
                secondary={"remaining_percent": 100, "resets_at": self.clock.return_value + 7 * 86400, "window_minutes": 10080},
            )
            self.assertIsNone(ev)
        self.clock.return_value = t0 + 40 * 60 + 9000
        self.assertIsNone(self.mon.observe_quota(
            account_id="idle-hi-freq", account_label="IdleHF", observed_at=self.clock.return_value,
            secondary={"remaining_percent": 100, "resets_at": self.clock.return_value + 7 * 86400, "window_minutes": 10080},
        ))

        # 2. Locked 100% account (resets_at already 2 days into 7d cycle): early shift +48h triggers cycle_shift_only.
        self.clock.return_value = t0
        self.assertIsNone(self.mon.observe_quota(
            account_id="locked-100", account_label="Warmed", observed_at=t0,
            secondary={"remaining_percent": 100, "resets_at": t0 + 5 * 86400, "window_minutes": 10080},
        ))
        ev_locked = self.mon.observe_quota(
            account_id="locked-100", account_label="Warmed", observed_at=t0 + 60,
            secondary={"remaining_percent": 100, "resets_at": t0 + 7 * 86400, "window_minutes": 10080},
        )
        self.assertIsNotNone(ev_locked)
        self.assertEqual(ev_locked["detection_basis"], "cycle_shift_only")
        self.assertEqual(ev_locked["prev_weekly_remaining_percent"], 100)
        self.assertEqual(ev_locked["curr_weekly_remaining_percent"], 100)
        self.assertEqual(ev_locked["shifted_hours"], 48.0)

        # 3. Frequent polling (every 10 min for 40 min) with fixed resets_at confirms anchor via stability rule,
        #    then a +3h forward shift triggers cycle_shift_only even though initial snapshot was near 7d.
        fixed_reset = t0 + 7 * 86400 - 300
        for step in range(4):
            self.clock.return_value = t0 + step * 600
            self.assertIsNone(self.mon.observe_quota(
                account_id="stable-poll", account_label="Polled", observed_at=self.clock.return_value,
                secondary={"remaining_percent": 100, "resets_at": fixed_reset, "window_minutes": 10080},
            ))
        self.clock.return_value = t0 + 4 * 600
        ev_stable = self.mon.observe_quota(
            account_id="stable-poll", account_label="Polled", observed_at=self.clock.return_value,
            secondary={"remaining_percent": 100, "resets_at": fixed_reset + 3 * 3600, "window_minutes": 10080},
        )
        self.assertIsNotNone(ev_stable)
        self.assertEqual(ev_stable["detection_basis"], "cycle_shift_only")
        self.assertEqual(ev_stable["id"], ev_locked["id"])
        self.assertEqual(ev_stable["account_count"], 2)
        stable = next(e for e in json.loads(self.path.read_text())["inferred_resets"] if e["account_id"] == "stable-poll")
        self.assertEqual(stable["shifted_hours"], 3.0)

        # 4. 99% -> 100% with +166h shift is detected as cycle_shift_only (not missed anymore).
        self.clock.return_value = t0
        self.assertIsNone(self.observe(99, account="used-1pct", due=7200))
        ev_99 = self.observe(100, account="used-1pct", due=7 * 86400)
        self.assertIsNotNone(ev_99)
        self.assertEqual(ev_99["detection_basis"], "cycle_shift_only")
        self.assertEqual(ev_99["shifted_hours"], 166.0)

    def test_silent_reset_detects_post_reset_partial_usage_and_cycle_shift(self):
        # 1. Exhausted 0% -> 99% with weekly reset shifted forward (+4 days): real-world 1% post-reset usage
        self.observe(0, account="shifted-99", due=3 * 86400)
        event_99 = self.observe(99, account="shifted-99", due=7 * 86400)
        self.assertIsNotNone(event_99)
        self.assertEqual(event_99["prev_weekly_remaining_percent"], 0)
        self.assertEqual(event_99["curr_weekly_remaining_percent"], 99)

        # 2. Exhausted 0% -> 70% with weekly reset shifted forward: heavy post-reset usage before delayed poll
        self.observe(0, account="shifted-70", due=3 * 86400)
        event_70 = self.observe(70, account="shifted-70", due=7 * 86400)
        self.assertIsNotNone(event_70)
        self.assertEqual(event_70["curr_weekly_remaining_percent"], 70)

        # 3. In-place refill (same resets_at) with 1% or 5% already consumed before poll
        self.observe(0, account="inplace-99", due=3 * 86400)
        self.assertIsNotNone(self.observe(99, account="inplace-99", due=3 * 86400))
        self.observe(0, account="inplace-95", due=3 * 86400)
        self.assertIsNotNone(self.observe(95, account="inplace-95", due=3 * 86400))

    def test_duplicate_wave_and_hour(self):
        self.observe(45)
        first = self.observe(100)
        self.reload()
        self.clock.return_value += 100
        self.observe(30, due=4 * 86400)
        self.assertIsNone(self.observe(100))
        self.clock.return_value += 3600
        self.observe(45)
        self.assertIsNone(self.observe(100))
        self.assertEqual(self.mon.get_status()["inferred_reset"], first)
        self.observe(30, due=4 * 86400)
        self.assertIsNotNone(self.observe(100))

    def test_same_second_resets_surface_each_undismissed_account(self):
        for first, second in (("A", "B"), ("B", "A")):
            with self.subTest(first=first):
                self.path = self.root / f"dismiss-{first}.json"
                self.reload()
                self.observe(45, account=first)
                initial = self.observe(100, account=first)
                self.assertTrue(self.mon.get_status()["has_alert"])
                self.assertFalse(self.mon.dismiss(initial["id"])["has_alert"])
                self.reload()
                self.observe(35, account=second)
                wave = self.observe(100, account=second)
                self.assertEqual(wave["account_id"], "A")
                self.assertEqual(wave["detected_at"], self.published)
                self.assertEqual([m["account_id"] for m in wave["corroborated_accounts"]], ["A", "B"])
                self.assertTrue(wave["dismissed"])
                status = self.mon.get_status()
                self.assertFalse(status["has_alert"])
                self.assertEqual(status["inferred_reset"], wave)
                self.assertEqual(status["last_inferred_reset"], wave)
                self.assertEqual(len(status["recent_resets"]), 1)
                self.mon.dismiss(f"inferred:B:{self.published}")
                self.assertCountEqual(json.loads(self.path.read_text())["dismissed_ids"],
                                      [f"inferred:{aid}:{self.published}" for aid in ("A", "B")])

    def test_delayed_idle_poll_only_extends_realized_official_coverage(self):
        self.observe(20)
        self.refresh(self.post("Enjoy a full usage reset"))
        self.clock.return_value += 61
        self.observe(30, account="B")
        self.clock.return_value = self.published + 20 * 3600
        self.assertIsNone(self.observe(100))
        self.assertIsNotNone(self.observe(100, account="B"))
        status = self.mon.get_status(force=False)
        self.assertEqual(status["inferred_reset"]["account_id"], "B")
        self.assertEqual(status["inferred_reset"]["account_count"], 1)
        self.path = self.root / "unconfirmed.json"
        self.reload()
        self.clock.return_value = self.published
        self.observe(25)
        self.refresh(self.post("Tomorrow = Reset"))
        covers = self.mon._official_reset_covers
        for offset, expected in ((59, False), (60, True), (36 * 3600, True), (36 * 3600 + 1, False)):
            self.assertEqual(covers(self.mon._state, self.published + offset, prev_observed_at=self.published), expected)
        self.clock.return_value += 2 * 86400
        self.assertIsNotNone(self.observe(100))

    def test_idle_corroboration_keeps_earliest_detection_tight_window_and_dismissal(self):
        t0 = self.published
        for gap in (100 * 60, 36 * 3600):
            with self.subTest(gap=gap):
                self.path = self.root / f"idle-{gap}.json"
                self.reload()
                self.clock.return_value = t0 - 600
                self.observe(40)
                self.clock.return_value = t0 - 60
                self.observe(15, account="B")
                self.clock.return_value = t0
                first = self.observe(100)
                self.mon.dismiss(first["id"])
                self.reload()
                self.clock.return_value = t0 + gap
                wave = self.observe(99, account="B")
                self.assertEqual((wave["id"], wave["detected_at"], wave["prev_observed_at"]), (first["id"], t0, t0 - 600))
                self.assertEqual((wave["account_count"], wave["window_start_at"], wave["latest_detected_at"]),
                                 (2, t0 - 60, t0 + gap))
                self.assertTrue(wave["dismissed"])
                self.reload()
                status = self.mon.get_status()
                self.assertFalse(status["has_alert"])
                self.assertEqual(status["last_inferred_reset"], wave)
                self.assertEqual(status["inferred_reset"], wave if gap < 86400 else None)
                self.assertEqual(status["last_reset_at"], t0)
                row, = status["recent_resets"]
                self.assertEqual(row, {
                    "id": first["id"], "source": "inferred_quota", "reset_at": t0, "reset_iso": tibo._iso(t0),
                    "window_start_at": t0 - 60, "window_end_at": t0 + gap, "time_precision": "detected_window",
                    "is_estimated_deadline": False, "label": "Work", "url": None, "account_id": "A",
                    "account_label": "Work", "account_count": 2, "accounts": wave["corroborated_accounts"],
                    "detection_basis": "quota_refill", "prev_weekly_remaining_percent": 40,
                    "curr_weekly_remaining_percent": 100, "hours_before_normal_reset": 72.0, "shifted_hours": 0.0,
                    "interval_hours_from_prev": None,
                })

    def test_pre_reset_observation_after_stagger_starts_independent_wave(self):
        self.observe(25)
        first = self.observe(100)
        self.clock.return_value += 2 * 3600 + 1
        self.observe(40, account="B")
        self.clock.return_value += 3600
        second = self.observe(100, account="B")
        status = self.mon.dismiss(second["id"])
        self.assertTrue(status["has_alert"])
        self.assertEqual(status["inferred_reset"], first)
        self.assertEqual(status["last_inferred_reset"]["id"], second["id"])
        self.assertEqual([r["account_count"] for r in status["recent_resets"]], [1, 1])
        self.assertEqual(status["recent_resets"][0]["interval_hours_from_prev"], 3.0)

    def test_wave_gap_boundaries_and_intervening_official_reset(self):
        t0 = self.published
        first = {"id": "1", "account_id": "A", "detected_at": t0}
        for prev, limit in ((None, 12), (t0, 72), (t0 + 7200, 24)):
            for extra in (0, 1):
                with self.subTest(prev=prev, limit=limit, extra=extra):
                    second = {"id": "2", "account_id": "B", "detected_at": t0 + limit * 3600 + extra}
                    if prev is not None:
                        second["prev_observed_at"] = prev
                    waves = self.mon._cluster_inferred_waves([second, first], self.mon._state, set())
                    self.assertEqual(len(waves), 1 + extra)
        second = {"id": "2", "account_id": "B", "detected_at": t0 + 20 * 3600, "prev_observed_at": t0}
        state = {**self.mon._state, "official_reset_history": [{"reset_at": t0 + 7 * 3600, "author_verified": True}]}
        wave, = self.mon._cluster_inferred_waves([first, second], state, set())
        self.assertEqual((wave["id"], wave["account_count"]), ("1", 1))

    def test_partial_official_coverage_suppresses_whole_wave(self):
        self.clock.return_value += 11 * 3600
        for account in ("A", "B"):
            self.observe(30, account=account)
        self.clock.return_value += 55 * 60
        self.observe(100)
        self.clock.return_value += 10 * 60
        self.assertEqual(self.observe(100, account="B")["account_count"], 2)
        status = self.refresh(self.post("We just reset weekly limits"))
        self.assertFalse(status["has_alert"])
        self.assertIsNone(status["inferred_reset"])
        self.assertIsNone(status["last_inferred_reset"])
        self.assertEqual([r["source"] for r in status["recent_resets"]], ["official_post"])
        self.reload()
        self.assertEqual(self.mon.get_status()["recent_resets"], status["recent_resets"])

    def test_whole_wave_eviction_and_intervals_before_truncation(self):
        for i in range(21):
            for account, delay in (("A", 0), ("B", 600)):
                self.clock.return_value = self.published + i * 86400 + delay
                self.observe(20, account=account, due=(i + 3) * 86400)
                wave = self.observe(100, account=account, due=(i + 4) * 86400)
            self.assertEqual(wave["account_count"], 2)
            if i == 0:
                stale = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
        status = stale.dismiss("other")
        raw = json.loads(self.path.read_text())["inferred_resets"]
        self.assertEqual(len(raw), 40)
        self.assertEqual(sorted(e["detected_at"] for e in raw), [
            self.published + i * 86400 + delay for i in range(1, 21) for delay in (0, 600)
        ])
        rows = status["recent_resets"]
        self.assertEqual([r["reset_at"] for r in rows], [self.published + i * 86400 for i in range(20, 10, -1)])
        self.assertEqual([r["interval_hours_from_prev"] for r in rows], [24.0] * 10)
        self.assertTrue(all(r["account_count"] == 2 for r in rows))
        self.clock.return_value = self.published + 31 * 86400 + 1
        self.mon.get_status(enabled=False)
        remaining = json.loads(self.path.read_text())["inferred_resets"]
        self.assertEqual(len(remaining), 38)
        self.assertEqual(min(e["detected_at"] for e in remaining), self.published + 2 * 86400)

    def test_independent_alerts_and_disabled_status(self):
        self.observe(45)
        inferred = self.observe(100)
        status = self.refresh(self.post("Global reset in 12 hours"))
        self.assertEqual(status["plan_status"], "scheduled")
        self.assertTrue(status["has_alert"])
        disabled = self.mon.get_status(enabled=False)
        self.assertEqual(disabled["plan_status"], "disabled")
        self.assertFalse(disabled["has_alert"])
        self.assertTrue(self.mon.dismiss("1")["has_alert"])
        both = self.mon.dismiss(inferred["id"])
        self.assertFalse(both["has_alert"])
        self.assertEqual(both.keys(), status.keys())

    def test_missing_baseline_time_and_out_of_order_reads(self):
        self.mon.observe_quota(account_id="A", secondary={"remaining_percent": 45})
        self.assertIsNone(self.observe(100))
        self.clock.return_value -= 60
        self.observe(30)
        self.clock.return_value += 120
        self.assertIsNone(self.observe(100))
        self.assertIsNone(self.mon.get_status()["last_inferred_reset"])

    def quota(self, used):
        return {"rateLimits": {
            "primary": {"usedPercent": 5, "resetsAt": self.published + 3600},
            "secondary": {"usedPercent": used, "resetsAt": self.published + 3 * 86400},
        }, "rateLimitResetCredits": {"availableCount": 2}}

    def test_excluded_scopes_cannot_create_or_revoke_weekly_plan(self):
        five = "We will reset only 5h limits, not weekly, tomorrow at 6pm PST"
        self.assertEqual(tibo.extract_reset_event(self.post(five))["scope"], "five_hour")
        for text in (five, "We will reset the daily limits at 6pm UTC",
                     "Hourly usage reset in 2 hours", "Monthly Codex reset tomorrow at 4pm PT"):
            with self.subTest(text=text):
                self.assertFalse(tibo.classify_reset_post(text))
                self.assertFalse(self.refresh(self.post(text))["has_alert"])
        self.assertTrue(self.refresh(self.post("Global reset in 24 hours"))["has_alert"])
        for window in ("daily", "24h", "24-hour", "24 hours", "1-day", "1d"):
            with self.subTest(window=window):
                status = self.refresh(self.post(f"No {window} reset today", "2"))
                self.assertEqual(status["active_plan"]["id"], "1")

    def test_unaffected_weekly_limits_do_not_expand_five_hour_scope(self):
        for note in ("weekly limits are unaffected", "weekly quota is unchanged",
                     "weekly limits will be excluded", "weekly quotas remain unaffected",
                     "weekly limits are not affected"):
            with self.subTest(note=note):
                post = self.post(f"We will reset the 5h limits at 6pm PT, {note}.")
                self.assertEqual(tibo.extract_reset_event(post)["scope"], "five_hour")
                self.assertFalse(self.refresh(post)["has_alert"])

    def test_repost_text_cannot_authenticate_a_post(self):
        text = "Reposted by @thsottiaux Global reset in 4 hours"
        row = self.post(text, author_handle=None)
        rss = f"<rss><channel><item><guid>1</guid><title>{text}</title></item></channel></rss>"
        for post in (tibo.parse_json_feed(json.dumps([row]))[0], tibo.parse_rss_or_atom(rss)[0]):
            self.assertFalse(post["author_verified"])
            self.assertFalse(post["url"])
        self.assertFalse(self.refresh(row)["has_alert"])

    def test_mentions_are_not_author_proof_or_repost_headers(self):
        message = "Global reset in 2 hours"
        rows = [
            self.post("@thsottiaux " + message, author_handle=None),
            self.post("@someone " + message, "2", author_handle=None, url="https://x.com/thsottiaux/status/2"),
            self.post("@someone " + message, "3"),
            self.post("RT @other " + message, "4"),
            self.post("Retweeted @other " + message, "5"),
        ]
        parsed = tibo.parse_json_feed(json.dumps(rows))
        self.assertEqual([p["author_verified"] for p in parsed], [False, True, True, False, False])
        self.assertFalse(self.refresh(rows[0], *rows[3:])["has_alert"])
        self.assertTrue(self.refresh(rows[1])["has_alert"])

    def test_legacy_synthetic_author_links_are_discarded(self):
        def legacy(pid, text):
            return self.post(text, pid, url=f"https://x.com/thsottiaux/status/{pid}")

        completed = legacy("1", "We have reset weekly usage limits")
        self.path.write_text(json.dumps({
            "schema_version": 1, "checked_at": self.published, "ok": True, "dismissed_ids": ["9"],
            "posts": [completed, legacy("2", "Global reset in 2 hours"), legacy("3", "Weekly reset by EOD")],
            "last_known_reset": completed, "reset_history_timestamps": [self.published],
        }), encoding="utf-8")
        self.reload()
        status = self.mon.get_status()
        self.assertFalse(status["has_alert"])
        self.assertIsNone(status["last_reset_at"])
        cache = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(cache["dismissed_ids"], ["9"])
        for key in ("posts", "active_plans", "unconfirmed_plan", "last_known_reset"):
            self.assertFalse(cache[key])

    def test_snowflake_beats_cached_relative_age(self):
        pid = (self.published * 1000 - 1288834974657) << 22
        for age in ("2h", "45m", "1d"):
            self.feed.return_value = f"[{age}](https://x.com/thsottiaux/status/{pid}) Global reset in 3 hours"
            self.clock.return_value += 1200
            plan = self.mon.get_status(force=True)["active_plan"]
            self.assertEqual(plan["published_at"], self.published)
            self.assertEqual(plan["scheduled_at"], self.published + 10800)
            self.assertEqual(json.loads(self.path.read_text())["plan_revision"][0], self.published)

    def test_time_zone_names_seasonal_offsets_and_unknown_zone(self):
        with mock.patch.object(tibo, "ZoneInfo", side_effect=tibo.ZoneInfoNotFoundError):
            for name, winter, summer in (
                ("ET", 17, 16), ("Eastern time", 17, 16), ("CT", 18, 17), ("Central time", 18, 17),
                ("MT", 19, 18), ("Mountain time", 19, 18), ("PT", 20, 19), ("Pacific time", 20, 19),
                ("BST", 11, 11), ("AEST", 2, 2), ("AEDT", 1, 1), ("IST", 6.5, 6.5),
            ):
                for month, hour in ((1, winter), (7, summer)):
                    with self.subTest(name=name, month=month):
                        date = f"2027-{month:02d}-10"
                        event = tibo.extract_reset_event(self.post(f"Global reset on {date} at 12pm {name}"))
                        minute = "30" if hour == 6.5 else "00"
                        self.assertEqual(event["scheduled_iso"], f"{date}T{int(hour):02d}:{minute}:00+00:00")
        for zone in ("XYZ", "Mars time", "(ZZT)"):
            status = self.refresh(self.post(f"Weekly reset tomorrow at 6pm {zone}"))
            self.assertFalse(status["has_alert"])
            self.assertIsNone(status["unconfirmed_plan"]["scheduled_at"])

    def test_reset_clause_and_reschedule_destination(self):
        status = self.refresh(self.post("We will reset weekly limits by EOD. More details at 10am PT."))
        self.assertFalse(status["has_alert"])
        self.assertEqual(status["unconfirmed_plan"]["time_precision"], "unknown")
        for phrase in ("Moving the weekly reset", "Weekly reset moved", "Weekly reset rescheduled"):
            status = self.refresh(self.post(phrase + " from 4pm to 6pm PT"))
            self.assertEqual(status["active_plan"]["scheduled_iso"], "2026-12-02T02:00:00+00:00")

    def test_preposition_before_explicit_timezone(self):
        status = self.refresh(self.post("We will reset weekly limits tomorrow at 5pm in Pacific time."))
        self.assertEqual(status["active_plan"]["scheduled_iso"], "2026-12-02T01:00:00+00:00")
        status = self.refresh(self.post("Weekly reset tomorrow at 6pm in New Zealand time", "2"))
        self.assertFalse(status["has_alert"])
        self.assertEqual(status["unconfirmed_plan"]["time_precision"], "unknown")
        self.assertIsNone(status["unconfirmed_plan"]["scheduled_at"])

    def test_joined_details_clause_cannot_supply_reset_time(self):
        for separator in (", with more details", " and share more details", ", and share more details"):
            with self.subTest(separator=separator):
                status = self.refresh(self.post(f"We will reset weekly limits by EOD{separator} at 10am PT."))
                self.assertFalse(status["has_alert"])
                self.assertEqual(status["unconfirmed_plan"]["time_precision"], "unknown")

    def test_today_and_future_passive_tense(self):
        status = self.refresh(self.post("We reset weekly limits today at 5am UTC."))
        self.assertEqual(status["latest_reset_post"]["kind"], "completed")
        self.assertEqual(status["last_reset_at"], self.published)
        self.assertFalse(status["has_alert"])
        for verb in ("will be completed", "will be done", "will be live", "is going to be completed"):
            with self.subTest(verb=verb):
                status = self.refresh(self.post(f"Weekly reset {verb} at 5pm PT tomorrow.", "2"))
                self.assertTrue(status["has_alert"])
                self.assertEqual(status["active_plan"]["scheduled_iso"], "2026-12-02T01:00:00+00:00")
                self.assertEqual(status["last_reset_text"], "We reset weekly limits today at 5am UTC.")

    def test_past_clock_requires_a_future_cue_to_roll_forward(self):
        status = self.refresh(self.post("We reset weekly limits at 5am UTC."))
        self.assertEqual(status["latest_reset_post"]["kind"], "completed")
        self.assertFalse(status["has_alert"])
        status = self.refresh(self.post("We will reset weekly limits at 5am UTC.", "2"))
        self.assertEqual(status["active_plan"]["scheduled_iso"], "2026-12-02T05:00:00+00:00")

    def test_early_completion_invalidates_plans_and_blocks_stale_replay(self):
        self.clock.return_value += 100
        old = self.post("Weekly reset in 2 hours")
        done = self.post("We have reset weekly limits", "2", published_at=self.published + 10)
        newer = self.post("Global reset by EOD", "3", published_at=self.published + 20)
        self.assertTrue(self.refresh(old)["has_alert"])
        self.assertIsNone(self.refresh(done)["active_plan"])
        self.reload()
        self.assertFalse(self.refresh(old)["has_alert"])
        self.assertIsNotNone(self.refresh(newer, done)["unconfirmed_plan"])
        done["published_at"] += 30
        self.assertIsNone(self.refresh(done)["unconfirmed_plan"])

    def test_baseline_requires_same_fingerprint_even_when_one_is_missing(self):
        for aid, before, after in (("A", "one", "two"), ("B", None, "two"), ("C", "one", None)):
            for fingerprint, remaining in ((before, 35), (after, 100)):
                event = self.mon.observe_quota(
                    account_id=aid, account_fingerprint=fingerprint,
                    secondary={"remaining_percent": remaining, "resets_at": self.published + 7200},
                )
                self.assertIsNone(event)
            stored = json.loads(self.path.read_text())["quota_baselines"][aid]
            self.assertEqual(stored["account_fingerprint"], after)
            self.assertEqual(stored["remaining_percent"], 100)

    def test_live_login_swap_and_auth_identity_fallback(self):
        self.client.tibo_monitor = self.mon
        self.rpc.side_effect = [self.quota(55), self.quota(0)] * 2
        for email in ("a@example.org", "b@example.org"):
            self.client._account = {"email": email}
            self.client._fetch_rate_limits_live()
            self.assertNotIn(email, self.path.read_text())
        self.client._account = {}
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.root)}):
            for real_id in ("first", "second"):
                (self.root / "auth.json").write_text(json.dumps({"tokens": {"account_id": real_id}}))
                self.client._fetch_rate_limits_live()
        self.assertIsNone(self.mon.get_status()["last_inferred_reset"])

    def test_same_email_workspace_swap_replaces_live_baseline(self):
        self.client.tibo_monitor = self.mon
        self.client._account = {"email": "shared@example.org"}
        self.rpc.side_effect = [self.quota(55), self.quota(0)] * 2
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.root)}):
            for workspace in ("team-one", "team-two"):
                auth = {"tokens": {"account_id": workspace, "user_id": "same-user"}}
                (self.root / "auth.json").write_text(json.dumps(auth), encoding="utf-8")
                self.client._fetch_rate_limits_live()
            self.assertIsNone(self.mon.get_status()["last_inferred_reset"])
            self.client._fetch_rate_limits_live()
            self.client._fetch_rate_limits_live()
        self.assertTrue(self.mon.get_status()["has_alert"])
        self.assertNotIn("team-two", self.path.read_text())

    def test_remove_import_and_replace_clear_reused_account_id(self):
        self.client.tibo_monitor = self.mon
        self.client.set_prefs({"codex_accounts": [
            {"id": "primary", "label": "Primary", "codex_home": str(self.root)},
            {"id": "reuse", "label": "Reuse", "codex_home": str(self.root)},
        ]})
        self.observe(35, account="reuse")
        self.client.remove_account("reuse")
        self.assertNotIn("reuse", json.loads(self.path.read_text())["quota_baselines"])
        self.observe(35, account="reuse")
        imported = self.client.import_account(label="reuse", codex_home=str(self.root))
        self.assertEqual(imported["account"]["id"], "reuse")
        self.assertIsNone(self.observe(100, account="reuse"))
        self.observe(35, account="reuse")
        self.client.set_prefs({"codex_accounts": [
            {"id": "reuse", "label": "Reuse", "codex_home": str(self.root / "other")},
        ]})
        self.assertIsNone(self.observe(100, account="reuse"))

    def test_nonweekly_window_neither_seeds_nor_triggers(self):
        for minutes in (300, 1440, 5759):
            secondary = {"window_minutes": minutes, "remaining_percent": 40, "resets_at": self.published + 86400}
            self.mon.observe_quota(account_id="short", secondary=secondary)
            self.observe(35)
            self.assertIsNone(self.mon.observe_quota(account_id="A", secondary={**secondary, "remaining_percent": 100}))
            cache = json.loads(self.path.read_text())
            self.assertNotIn("short", cache["quota_baselines"])
            self.assertEqual(cache["quota_baselines"]["A"]["remaining_percent"], 35)
        self.assertIsNotNone(self.mon.observe_quota(
            account_id="A", secondary={"window_minutes": 5760, "remaining_percent": 100},
        ))

    def test_dry_run_and_ineligible_policy_still_observe_jumps(self):
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                monitor = tibo.TiboResetMonitor(self.root / f"policy-{dry_run}.json", fetcher=self.feed)
                self.client.tibo_monitor = monitor
                self.rpc.side_effect = [self.quota(55), self.quota(0)]
                self.client._fetch_rate_limits_live()
                result = self.client.use_reset_credit(dry_run=dry_run)
                self.assertFalse(result["eligible"])
                self.assertTrue(monitor.get_status()["has_alert"])

    def test_only_successful_credit_refresh_suppresses_and_flag_resets_on_error(self):
        self.client.tibo_monitor = self.mon
        self.rpc.side_effect = [self.quota(55), {"outcome": "alreadyRedeemed"}, self.quota(0),
                                self.quota(55), {"outcome": "ineligible"}, self.quota(0), {"outcome": "reset"}]
        self.client._fetch_rate_limits_live()
        self.client.consume_reset_credit()
        self.assertIsNone(self.mon.get_status()["inferred_reset"])
        self.client._fetch_rate_limits_live()
        self.client.consume_reset_credit()
        self.assertTrue(self.mon.get_status()["has_alert"])
        with mock.patch.object(self.client, "get_rate_limits", side_effect=RuntimeError("offline")):
            with self.assertRaises(RuntimeError):
                self.client.consume_reset_credit()
        self.assertFalse(self.client._reset_credit_redeemed_refresh)

    def test_cross_instance_merge_removal_prune_and_atomic_replace(self):
        peer = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
        plan = self.refresh(self.post("Global reset in 2 hours"))["active_plan"]
        self.observe(45)
        peer.dismiss("first")
        self.mon.dismiss("second")
        event = peer.observe_quota(account_id="A", secondary={"remaining_percent": 100})
        self.assertIsNotNone(event)
        self.observe(35, account="B")
        self.observe(100, account="B")
        self.observe(45, account="C")
        self.clock.return_value += 30
        peer.observe_quota(account_id="C", secondary={"remaining_percent": 81})
        self.mon.observe_quota(account_id="C", secondary={"remaining_percent": 21}, observed_at=self.published)
        self.mon.clear_account_baseline("A")
        peer.dismiss("third")
        cache = json.loads(self.path.read_text())
        self.assertEqual(cache["dismissed_ids"], ["first", "second", "third"])
        self.assertEqual(len(cache["inferred_resets"]), 2)
        self.assertNotIn("A", cache["quota_baselines"])
        self.assertEqual(cache["quota_baselines"]["C"]["remaining_percent"], 81)
        self.assertEqual(peer.get_status()["active_plan"], plan)
        self.clock.return_value = plan["scheduled_at"]
        self.assertIsNone(peer.get_status(enabled=False)["active_plan"])
        self.mon.dismiss("fourth")
        self.assertFalse(json.loads(self.path.read_text())["active_plans"])
        before = self.path.read_bytes()
        with mock.patch.object(tibo.os, "replace", side_effect=OSError("interrupted")) as replace:
            with self.assertRaises(OSError):
                peer.dismiss("failed")
            temp, destination = replace.call_args.args
            self.assertEqual(temp.parent, destination.parent)
            self.assertFalse(temp.exists())
        self.assertEqual(self.path.read_bytes(), before)
        peer.dismiss("successful")
        self.assertNotIn("failed", json.loads(self.path.read_text())["dismissed_ids"])

    def test_unwritable_reminder_directory_does_not_block_quota(self):
        blocked = self.root / "not-a-directory"
        blocked.write_text("file")
        self.client.tibo_monitor = tibo.TiboResetMonitor(blocked / "cache.json")
        self.rpc.side_effect = [self.quota(55)]
        self.assertTrue(self.client._fetch_rate_limits_live()["available"])

    def test_simultaneous_instances_keep_all_dismissals_and_official_history(self):
        monitors = [tibo.TiboResetMonitor(self.path, fetcher=self.feed) for _ in range(4)]
        self.refresh(self.post("We have reset weekly quota"))
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda pair: pair[1].dismiss(str(pair[0])), enumerate(monitors)))
        cache = json.loads(self.path.read_text())
        self.assertCountEqual(cache["dismissed_ids"], ["0", "1", "2", "3"])
        self.assertEqual(cache["last_known_reset"]["published_at"], self.published)

    def test_live_quota_integration_and_monitor_failure(self):
        self.client.tibo_monitor = self.mon
        active = self.client.account_pool.get_active_account(self.client.get_prefs().get("codex_accounts"))
        self.rpc.side_effect = [self.quota(55), {"outcome": "reset"}, self.quota(0),
                                self.quota(55), self.quota(0), self.quota(0)]
        self.client._fetch_rate_limits_live()
        self.client.consume_reset_credit()
        self.assertIsNone(self.mon.get_status()["inferred_reset"])
        self.assertFalse(self.client._reset_credit_redeemed_refresh)
        self.client._fetch_rate_limits_live()
        self.clock.return_value += 10
        live = self.client._fetch_rate_limits_live()
        status = self.mon.get_status()
        self.assertTrue(status["has_alert"])
        event = status["inferred_reset"]
        self.assertEqual(event["account_id"], active["id"])
        self.assertEqual(event["account_label"], active.get("label") or active["id"])
        self.assertEqual(event["detected_at"], live["fetched_at"])
        self.assertEqual(event["prev_weekly_remaining_percent"], 45)
        with mock.patch.object(self.mon, "observe_quota", side_effect=OSError("disk full")):
            self.assertTrue(self.client._fetch_rate_limits_live()["available"])

    def test_stale_official_reset_history_is_ignored_and_pruned(self):
        ancient_ts = self.published - (tibo.OFFICIAL_RESET_HISTORY_MAX_AGE_SEC + 86400)
        ancient = self.post(
            "We have reset everyone's limits for gpt-5-codex to allow you all to benefit more from it today.",
            "1968163721034994139",
            published_at=ancient_ts,
        )
        # Fresh feed containing an ancient popular/syndication tweet must not populate last_official_reset
        status = self.refresh(ancient)
        self.assertIsNone(status["last_official_reset"])
        self.assertIsNone(status["last_reset_at"])
        self.assertFalse(status["has_alert"])
        # Already-cached ancient last_known_reset on disk must also be purged automatically
        self.path.write_text(json.dumps({
            "schema_version": 2,
            "checked_at": self.published,
            "ok": True,
            "posts": [],
            "dismissed_ids": [],
            "last_known_reset": {**ancient, "kind": "completed", "scope": "global"},
            "active_plans": [],
            "unconfirmed_plan": None,
            "plan_revision": [ancient_ts, "01968163721034994139"],
            "quota_baselines": {},
            "inferred_resets": [],
            "baseline_epochs": {},
        }), encoding="utf-8")
        self.reload()
        cleaned = self.mon.get_status()
        self.assertIsNone(cleaned["last_official_reset"])
        self.assertIsNone(cleaned["last_reset_at"])
        self.assertIsNone(json.loads(self.path.read_text(encoding="utf-8"))["last_known_reset"])

    def test_expired_scheduled_plan_promotes_to_last_official_reset_and_enjoy_phrasing(self):
        self.assertEqual(
            tibo.extract_reset_event(
                self.post("Enjoy reset usage limits for all paid users for Codex and ChatGPT Work!")
            )["kind"],
            "completed",
        )
        self.assertEqual(
            tibo.extract_reset_event(
                self.post("We are resetting weekly limits now for everyone.")
            )["kind"],
            "completed",
        )
        status = self.refresh(self.post("Global reset in 2 hours", "77"))
        sched = status["active_plan"]["scheduled_at"]
        self.assertIsNone(status["last_official_reset"])
        self.clock.return_value = sched + 60
        after = self.mon.get_status()
        self.assertIsNone(after["active_plan"])
        self.assertIsNotNone(after["last_official_reset"])
        self.assertEqual(after["last_official_reset"]["reset_at"], sched)
        self.assertEqual(after["last_reset_at"], sched)
        self.assertEqual(after["last_reset_source"], "official_post")

    def test_terse_reset_landing_phrasing_and_jina_headers(self):
        # Real-world terse @thsottiaux phrasing: "OK fine. Reset landing tomorrow by 4pm PST. Merry GPT-6.3 Astra."
        pub = 1797658903  # 2026-12-19T05:41:43Z = 2026-12-18 21:41:43 PST
        self.clock.return_value = pub + 3600
        text = "Tibo @thsottiaux OK fine. Reset landing tomorrow by 4pm PST. Merry GPT-6.3 Astra."
        status = self.refresh(self.post(text, "2134162240869916889", published_at=pub))
        self.assertTrue(status["has_alert"])
        self.assertEqual(status["plan_status"], "scheduled")
        plan = status["active_plan"]
        self.assertIsNotNone(plan)
        self.assertEqual(plan["scope"], "global")
        self.assertEqual(plan["source_timezone"], "PST")
        self.assertEqual(plan["scheduled_iso"], "2026-12-20T00:00:00+00:00")
        self.assertEqual(plan["time_phrase"], "tomorrow by 4pm PST")
        self.assertTrue(tibo.classify_reset_post(text))

        # Other terse launch/completion variants and markdown footer trimming
        self.assertEqual(
            tibo.extract_reset_event(self.post("Reset landing by 5am UTC.", "2", published_at=self.published))["scheduled_iso"],
            "2026-12-02T05:00:00+00:00",
        )
        self.assertEqual(
            tibo.extract_reset_event(self.post("Reset just landed!", "3", published_at=self.published))["kind"],
            "completed",
        )
        self.assertEqual(
            tibo.extract_reset_event(self.post("Factory reset coming tomorrow at 4pm PST", "4", published_at=self.published))["kind"],
            "irrelevant",
        )
        md = (
            "[](https://x.com/thsottiaux/status/2134162240869916889) [Tibo](https://x.com/thsottiaux) "
            "[@thsottiaux](https://x.com/thsottiaux) [9h](https://x.com/thsottiaux/status/2134162240869916889) "
            "OK fine. Reset landing tomorrow by 4pm PST. Merry GPT-6.3 Astra.\n"
            "## Log in or sign up for X\nPassword reset help"
        )
        parsed = tibo.parse_markdown_timeline(md)
        self.assertEqual(len(parsed), 1)
        self.assertNotIn("Log in or sign up", parsed[0]["text"])
        self.assertNotIn("Password reset", parsed[0]["text"])

        # Jina Reader requests must include markdown format + no-cache + retry once on transient SSL EOF
        seen_requests = []

        class _FakeResp:
            headers = type("H", (), {"get_content_charset": lambda self: "utf-8"})()

            def read(self, _n):
                return b"ok-body"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=None):
            seen_requests.append((req, timeout))
            if len(seen_requests) == 1:
                raise tibo.urllib.error.URLError("SSL EOF")
            return _FakeResp()

        with mock.patch("codex_mcp.tibo_monitor.urllib.request.urlopen", side_effect=fake_urlopen), \
             mock.patch("codex_mcp.tibo_monitor.time.sleep"):
            body = tibo._default_http_get("https://r.jina.ai/https://x.com/thsottiaux", timeout_sec=8.0)
        self.assertEqual(body, "ok-body")
        self.assertEqual(len(seen_requests), 2)
        req0, timeout0 = seen_requests[0]
        self.assertGreaterEqual(timeout0, 20.0)
        self.assertEqual(req0.get_header("X-return-format"), "markdown")
        self.assertEqual(req0.get_header("X-no-cache"), "true")
        self.assertEqual(req0.get_header("X-timeout"), "15")

    def test_announced_rollout_suppresses_false_unannounced_reset_and_back_to_100_completes(self):
        # 1. Tibo announces "Reset landing tomorrow by 4pm PST" (deadline = 2026-12-20T00:00:00Z)
        pub = 1797658903  # 2026-12-19T05:41:43Z
        deadline = 1797724800  # 2026-12-20T00:00:00Z
        rollout_ts = 1797717082  # 2026-12-19T21:51:22Z (~2h before 4pm PST deadline)
        confirm_ts = 1797718871  # 2026-12-19T22:21:11Z ("Back to 100%.")

        self.clock.return_value = pub + 600
        announce = self.post(
            "Tibo @thsottiaux OK fine. Reset landing tomorrow by 4pm PST. Merry GPT-6.3 Astra.",
            "2134162240869916889",
            published_at=pub,
        )
        status = self.refresh(announce)
        self.assertEqual(status["plan_status"], "scheduled")
        self.assertEqual(status["active_plan"]["scheduled_at"], deadline)

        # 2. User account refills early at 21:51Z during the announced "by 4pm PST" window -> NOT unannounced!
        self.clock.return_value = rollout_ts - 3600
        self.mon.observe_quota(
            account_id="default", account_label="Default", observed_at=self.clock.return_value,
            secondary={"remaining_percent": 43, "resets_at": rollout_ts + 100 * 3600},
            reset_credits_available=1,
        )
        self.clock.return_value = rollout_ts
        inferred = self.mon.observe_quota(
            account_id="default", account_label="Default", observed_at=rollout_ts,
            secondary={"remaining_percent": 100, "resets_at": rollout_ts + 7 * 86400},
            reset_credits_available=1,
        )
        self.assertIsNone(inferred)

        # 3. Tibo posts "Back to 100%. What will you do this weekend?" at 22:21Z -> closes active plan cleanly
        self.clock.return_value = confirm_ts + 60
        confirm = self.post(
            "Tibo @thsottiaux Back to 100%. What will you do this weekend?",
            "2134413765903069224",
            published_at=confirm_ts,
        )
        # Feed arrives newest-first just like Jina/X timelines
        after_confirm = self.refresh(confirm, announce)
        self.assertIsNone(after_confirm["active_plan"])
        self.assertIsNone(after_confirm["inferred_reset"])
        self.assertFalse(after_confirm["has_alert"])
        self.assertEqual(after_confirm["plan_status"], "quiet")
        self.assertEqual(after_confirm["last_reset_source"], "official_post")
        self.assertEqual(after_confirm["last_official_reset"]["id"], "2134413765903069224")
        self.assertEqual(after_confirm["last_official_reset"]["reset_at"], confirm_ts)

        # 4. Standalone "Back to 100%" with NO prior active plan must NOT false-positive as a reset
        fresh = tibo.TiboResetMonitor(self.root / "standalone-100.json", fetcher=self.feed)
        self.feed.return_value = json.dumps([confirm])
        standalone = fresh.get_status(force=True)
        self.assertIsNone(standalone["last_official_reset"])
        self.assertEqual(standalone["plan_status"], "quiet")

        # 5. Retroactive reconciliation: if quota jump was recorded before Tibo's completion post was polled,
        # polling the official post removes the false unannounced alert.
        retro_path = self.root / "retro-reconcile.json"
        retro = tibo.TiboResetMonitor(retro_path, fetcher=self.feed)
        self.clock.return_value = rollout_ts - 3600
        retro.observe_quota(
            account_id="default", observed_at=self.clock.return_value,
            secondary={"remaining_percent": 40, "resets_at": rollout_ts + 100 * 3600},
        )
        self.clock.return_value = rollout_ts
        self.assertIsNotNone(retro.observe_quota(
            account_id="default", observed_at=rollout_ts,
            secondary={"remaining_percent": 100, "resets_at": rollout_ts + 7 * 86400},
        ))
        self.assertEqual(retro.get_status()["plan_status"], "inferred_reset")
        self.clock.return_value = confirm_ts + 60
        self.feed.return_value = json.dumps([confirm, announce])
        reconciled = retro.get_status(force=True)
        self.assertIsNone(reconciled["inferred_reset"])
        self.assertFalse(reconciled["has_alert"])
        self.assertEqual(reconciled["last_reset_source"], "official_post")

    def test_enjoy_your_reset_tomorrow_is_scheduled_and_legacy_last_known_without_reset_at_loads(self):
        future_enjoy = tibo.extract_reset_event(self.post("Enjoy your reset tomorrow", "901"))
        self.assertEqual(future_enjoy["scope"], "global")
        self.assertEqual(future_enjoy["kind"], "scheduled")

        legacy_post = self.post(
            "We have reset everyone's usage limits", "902",
            published_at=self.published - 3600, author_verified=True,
        )
        self.path.write_text(json.dumps({
            "schema_version": 2,
            "parser_revision": tibo.PARSER_REVISION,
            "checked_at": self.published,
            "ok": True,
            "posts": [],
            "dismissed_ids": [],
            "last_known_reset": {**legacy_post, "kind": "completed", "scope": "global"},
            "active_plans": [],
            "unconfirmed_plan": None,
            "plan_revision": [self.published - 3600, "902".zfill(20)],
            "quota_baselines": {},
            "inferred_resets": [],
            "baseline_epochs": {},
        }), encoding="utf-8")
        self.reload()
        st = self.mon.get_status(force=False)
        self.assertIsNotNone(st["last_official_reset"])
        self.assertEqual(st["last_official_reset"]["reset_at"], self.published - 3600)
        self.assertEqual(len(st["recent_resets"]), 1)
        self.assertEqual(st["recent_resets"][0]["reset_at"], self.published - 3600)

    def test_stage3_review_regressions_reparse_out_of_order_cancellation_and_order_independence(self):
        # 1. Legacy v2 cache with "Enjoy your reset tomorrow" misclassified as completed is corrected on PARSER_REVISION=2 migration.
        wrong_post = {
            **self.post("Enjoy your reset tomorrow", "910", published_at=self.published, author_verified=True),
            "kind": "completed", "scope": "global",
            "reset_at": self.published, "reset_iso": tibo._iso(self.published),
        }
        self.path.write_text(json.dumps({
            "schema_version": 2, "parser_revision": 0, "checked_at": self.published, "ok": True,
            "posts": [self.post("Enjoy your reset tomorrow", "910", published_at=self.published, author_verified=True)],
            "dismissed_ids": [], "last_known_reset": wrong_post, "active_plans": [], "unconfirmed_plan": None,
            "plan_revision": [self.published, "910".zfill(20)], "quota_baselines": {}, "inferred_resets": [], "baseline_epochs": {},
        }), encoding="utf-8")
        self.reload()
        migrated = self.mon.get_status(force=False)
        self.assertIsNone(migrated["last_official_reset"])
        self.assertEqual(migrated["recent_resets"], [])
        self.assertIsNotNone(migrated["unconfirmed_plan"])
        self.assertEqual(migrated["unconfirmed_plan"]["id"], "910")

        # 2. Out-of-order late observe_quota(observed_at=T-600) must NOT delete valid official reset at T.
        self.path = self.root / "out-of-order.json"
        self.reload()
        self.clock.return_value = self.published
        self.refresh(self.post("Enjoy a full usage reset to start the year in style.", "911", published_at=self.published))
        self.observe(50, account="A")
        self.assertIsNone(self.mon.observe_quota(
            account_id="A", account_label="Work", observed_at=self.published - 600,
            secondary={"remaining_percent": 60, "resets_at": self.published + 3 * 86400},
        ))
        self.reload()
        after_late = self.mon.get_status(force=False)
        self.assertIsNotNone(after_late["last_official_reset"])
        self.assertEqual(after_late["last_official_reset"]["id"], "911")

        # 3. Order-independent wave-level official suppression (official first vs observations first).
        for official_first in (True, False):
            with self.subTest(official_first=official_first):
                self.path = self.root / f"order-indep-{official_first}.json"
                self.reload()
                t0 = self.published
                self.clock.return_value = t0
                if official_first:
                    self.refresh(self.post("We have reset weekly usage limits", "912", published_at=t0))
                self.clock.return_value = t0 + 11 * 3600
                self.observe(40, account="A")
                self.observe(40, account="B")
                self.clock.return_value = t0 + 11 * 3600 + 55 * 60
                res_a = self.observe(100, account="A")
                self.clock.return_value = t0 + 12 * 3600 + 5 * 60
                res_b = self.observe(100, account="B")
                if official_first:
                    self.assertIsNone(res_a)
                    self.assertIsNone(res_b)
                else:
                    self.refresh(self.post("We have reset weekly usage limits", "912", published_at=t0))
                st = self.mon.get_status(force=False)
                self.assertIsNone(st["inferred_reset"])
                self.assertIsNone(st["last_inferred_reset"])
                self.assertEqual(len(st["recent_resets"]), 1)
                self.assertEqual(st["recent_resets"][0]["source"], "official_post")

        # 4. Cancellation post fetched AFTER deadline revokes prematurely promoted official history.
        self.path = self.root / "late-cancel.json"
        self.reload()
        self.clock.return_value = self.published
        sched_status = self.refresh(self.post("Global reset at 10:00 UTC", "913", published_at=self.published))
        deadline = sched_status["active_plan"]["scheduled_at"]
        self.clock.return_value = deadline + 300
        # Simulate stale TTL wake-up: first get_status promotes deadline, then _refresh_live fetches 09:30 cancellation.
        self.feed.return_value = json.dumps([
            self.post("Global reset is cancelled today", "914", published_at=deadline - 1800),
            self.post("Global reset at 10:00 UTC", "913", published_at=self.published),
        ])
        revoked = self.mon.get_status(force=True)
        self.assertIsNone(revoked["active_plan"])
        self.assertIsNone(revoked["last_official_reset"])
        self.assertEqual(revoked["recent_resets"], [])

        # 5. Enjoy phrasing with weekday future time vs non-quota workspace vs today.
        self.assertEqual(
            tibo.extract_reset_event(self.post("Enjoy a full usage reset on Friday", "915", published_at=self.published))["kind"],
            "scheduled",
        )
        self.assertEqual(
            tibo.extract_reset_event(self.post("Enjoy a full reset of your workspace", "916", published_at=self.published))["kind"],
            "irrelevant",
        )
        self.assertEqual(
            tibo.extract_reset_event(self.post("Enjoy a full usage reset today", "917", published_at=self.published))["kind"],
            "completed",
        )

    def test_round2_review_regressions_migration_isolation_unconfirmed_36h_and_deadline_replacement(self):
        # 1. Stale pre-migration peer must NOT re-inject a corrected misclassified completed record after peer A migrates.
        wrong_post = {
            **self.post("Enjoy your reset tomorrow", "920", published_at=self.published, author_verified=True),
            "kind": "completed", "scope": "global",
            "reset_at": self.published, "reset_iso": tibo._iso(self.published),
        }
        self.path.write_text(json.dumps({
            "schema_version": 2, "parser_revision": 0, "checked_at": self.published, "ok": True,
            "posts": [self.post("Enjoy your reset tomorrow", "920", published_at=self.published, author_verified=True)],
            "dismissed_ids": [], "last_known_reset": wrong_post, "active_plans": [], "unconfirmed_plan": None,
            "plan_revision": [self.published, "920".zfill(20)], "quota_baselines": {}, "inferred_resets": [], "baseline_epochs": {},
        }), encoding="utf-8")
        peer_a = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
        peer_b = tibo.TiboResetMonitor(self.path, fetcher=self.feed)
        st_a = peer_a.get_status(force=False)
        self.assertIsNone(st_a["last_official_reset"])
        self.assertIsNotNone(st_a["unconfirmed_plan"])
        st_b = peer_b.dismiss("unrelated")
        self.assertIsNone(st_b["last_official_reset"])
        self.assertEqual(st_b["recent_resets"], [])
        self.assertIsNotNone(st_b["unconfirmed_plan"])

        # 2. Offline migration preserves valid contextual "Back to 100%" completion even after prior plan expired.
        self.path = self.root / "migrate-back-to-100.json"
        t0 = self.published
        plan_post = self.post("Weekly reset in 2 hours", "921", published_at=t0, author_verified=True)
        confirm_post = self.post("Back to 100%.", "922", published_at=t0 + 3600, author_verified=True)
        done_record = {
            **confirm_post, "kind": "completed", "scope": "global",
            "reset_at": t0 + 3600, "reset_iso": tibo._iso(t0 + 3600),
        }
        self.clock.return_value = t0 + 3 * 3600
        self.path.write_text(json.dumps({
            "schema_version": 2, "parser_revision": 0, "checked_at": t0 + 3 * 3600, "ok": True,
            "posts": [confirm_post, plan_post], "dismissed_ids": [], "last_known_reset": done_record,
            "active_plans": [], "unconfirmed_plan": None, "plan_revision": [t0 + 3600, "922".zfill(20)],
            "quota_baselines": {}, "inferred_resets": [], "baseline_epochs": {},
        }), encoding="utf-8")
        self.reload()
        preserved = self.mon.get_status(force=False)
        self.assertIsNotNone(preserved["last_official_reset"])
        self.assertEqual(preserved["last_official_reset"]["id"], "922")
        self.assertEqual(preserved["last_reset_at"], t0 + 3600)

        # 3. Migration must NOT reset plan_revision barrier and resurrect an already-cancelled plan.
        self.path = self.root / "migrate-cancelled-barrier.json"
        self.clock.return_value = t0 + 60
        x_plan = self.post("Global reset in 12 hours", "923", published_at=t0, author_verified=True)
        self.path.write_text(json.dumps({
            "schema_version": 2, "parser_revision": 0, "checked_at": t0 + 60, "ok": True,
            "posts": [x_plan], "dismissed_ids": [], "last_known_reset": None,
            "active_plans": [], "unconfirmed_plan": None, "plan_revision": [t0, "923".zfill(20)],
            "quota_baselines": {}, "inferred_resets": [], "baseline_epochs": {},
        }), encoding="utf-8")
        self.reload()
        still_cancelled = self.mon.get_status(force=False)
        self.assertIsNone(still_cancelled["active_plan"])
        self.assertFalse(still_cancelled["has_alert"])

        # 4. Unconfirmed plan (36h cap) must NOT swallow an independent account outside 36h via wave clustering.
        self.path = self.root / "unconfirmed-36h-wave.json"
        self.reload()
        self.clock.return_value = t0
        self.refresh(self.post("Tomorrow = Reset", "924", published_at=t0))
        self.clock.return_value = t0 + 34 * 3600
        self.observe(40, account="A")
        self.clock.return_value = t0 + 35 * 3600
        self.assertIsNone(self.observe(100, account="A"))
        self.clock.return_value = t0 + int(36.5 * 3600)
        self.observe(40, account="B")
        self.clock.return_value = t0 + 37 * 3600
        b_wave = self.observe(100, account="B")
        self.assertIsNotNone(b_wave)
        self.assertEqual(b_wave["account_id"], "B")
        self.assertEqual(b_wave["account_count"], 1)

        # 5. Mixed wave preservation: promoted deadline D superseded later by true completion at D-2h
        #    yields identical wave account_count and detected_at regardless of completion arrival order.
        results = []
        for completion_first in (True, False):
            with self.subTest(completion_first=completion_first):
                self.path = self.root / f"deadline-replace-{completion_first}.json"
                self.reload()
                self.clock.return_value = t0
                plan_st = self.refresh(self.post("Global reset landing by 10:00 UTC", "925", published_at=t0))
                deadline = plan_st["active_plan"]["scheduled_at"]
                comp_ts = deadline - 2 * 3600
                comp_post = self.post("We just reset weekly limits", "926", published_at=comp_ts)
                if completion_first:
                    self.clock.return_value = comp_ts + 60
                    self.refresh(comp_post)
                else:
                    self.clock.return_value = deadline + 60
                    self.mon.get_status(force=False)  # promotes deadline D
                self.clock.return_value = deadline - 3600
                self.observe(30, account="A", due=deadline + 4 * 86400 - self.published)
                self.clock.return_value = deadline + 5 * 3600
                self.observe(30, account="B", due=deadline + 4 * 86400 - self.published)
                self.clock.return_value = deadline + 20 * 3600
                self.observe(100, account="A", due=deadline + 4 * 86400 - self.published)
                self.clock.return_value = deadline + 21 * 3600
                self.observe(100, account="B", due=deadline + 4 * 86400 - self.published)
                if not completion_first:
                    self.refresh(comp_post)
                st = self.mon.get_status(force=False)
                inf = st["inferred_reset"]
                self.assertIsNotNone(inf)
                results.append((inf["account_id"], inf["detected_at"], inf["account_count"]))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][2], 2)


class TestQuotaDrainHandbackAndMultiAccountRotation(ClientTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.set_prefs({"codex_enabled": True})
        self.enterContext(mock.patch("codex_mcp.client.time.time", return_value=NOW))
        self.enterContext(mock.patch("codex_mcp.account_pool.time.time", return_value=NOW))

    def test_auto_switch_ranks_resets_then_balances_and_pool_order_not_priority(self) -> None:
        auth_home = self.root / "auth-home"
        auth_home.mkdir()
        (auth_home / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
        accounts = [
            {"id": aid, "label": aid, "codex_home": str(auth_home), "priority": priority}
            for aid, priority in (("a", 1), ("b", 1), ("c", 2))
        ]
        self.client.set_prefs({"codex_accounts": accounts})
        self.client.switch_account("a")
        pool = self.client.account_pool
        late = {
            "primary_remaining_percent": 90, "secondary_remaining_percent": 90,
            "resets_at": NOW + 600, "secondary_resets_at": NOW + 1800,
        }
        early = {
            "primary_remaining_percent": 30, "secondary_remaining_percent": 30,
            "resets_at": NOW + 1200, "secondary_resets_at": NOW + 1500,
        }
        pool.update_runtime("b", late)
        pool.update_runtime("c", early)
        for key, reason, selected_id in (
            ("secondary_resets_at", "earliest_weekly_reset", "c"),
            ("resets_at", "earliest_five_hour_reset", "b"),
            ("secondary_remaining_percent", "highest_weekly_balance", "b"),
            ("primary_remaining_percent", "highest_five_hour_balance", "b"),
            (None, "pool_order", "b"),
        ):
            with self.subTest(reason=reason):
                candidate = pool.pick_auto_switch_candidate(accounts)
                self.assertEqual((candidate["id"], candidate["selection_reason"]), (selected_id, reason))
                if key:
                    pool.update_runtime("c", {key: late[key]})

        pool.update_runtime("c", early)
        self.assertEqual(self.client.rotate_next_account()["active_account"]["id"], "c")
        self.client.switch_account("a")
        self.assertEqual(self.client.switch_to_best_account()["active_account"]["id"], "c")
        self.client.switch_account("a")
        pool.update_runtime("c", late)
        accounts[2]["priority"] = 1
        tied = pool.pick_auto_switch_candidate(accounts)
        self.assertEqual((tied["id"], tied["selection_reason"]), ("b", "pool_order"))
        self.assertEqual(pool.pick_auto_switch_candidate(accounts, exclude_ids={"b"})["selection_reason"], "only_candidate")

        # With both reset timestamps past or missing, the effective balances break ties.
        pool.update_runtime("b", {
            "primary_remaining_percent": 80, "secondary_remaining_percent": 80,
            "resets_at": None, "secondary_resets_at": None,
        })
        pool.update_runtime("c", {
            "primary_remaining_percent": 0, "secondary_remaining_percent": 80,
            "resets_at": NOW - 1, "secondary_resets_at": None, "last_checked_at": NOW - 2,
        })
        candidate = pool.pick_auto_switch_candidate(accounts)
        self.assertEqual((candidate["id"], candidate["selection_reason"]), ("c", "highest_five_hour_balance"))
        pool.update_runtime("c", {
            "secondary_remaining_percent": 20, "secondary_resets_at": NOW - 1,
        })
        candidate = pool.pick_auto_switch_candidate(accounts)
        # The ready account outranks an assumed reset, even with no known reset time.
        self.assertEqual((candidate["id"], candidate["selection_reason"]), ("b", "only_candidate"))
        self.assertEqual(pool.pick_calibration_candidate(accounts)["id"], "c")

    def test_assumed_reset_ranks_for_calibration_without_creating_quota(self) -> None:
        (self.root / "auth.json").write_text('{"token":"dummy"}', encoding="utf-8")
        accounts = [{"id": aid, "codex_home": str(self.root)} for aid in ("a", "low", "due", "rich", "later")]
        pool = self.client.account_pool
        pool.set_active_account("a", accounts)
        week = 7 * 86400
        observed = NOW - 3 * week + 300
        for aid, balance, reset in (("low", 10, NOW + 60), ("due", 0, observed),
                                    ("rich", 50, NOW + 600), ("later", None, NOW - 1)):
            pool.update_runtime(aid, {
                "primary_remaining_percent": 20, "secondary_remaining_percent": balance,
                "secondary_resets_at": reset, "last_checked_at": reset - 1000,
            })
        status = pool.build_status(accounts, rotation_enabled=True)
        self.assertEqual([(i["switch_rank"], i["id"], i["switch_group"]) for i in status["accounts"]], [
            (0, "a", "active"), (1, "rich", "ready"), (2, "due", "assumed_reset"),
            (3, "later", "assumed_reset"), (4, "low", "low_weekly_warning"),
        ])
        self.assertEqual(status["healthy_accounts"], 2)
        self.assertEqual(status["best_account_id"], "rich")
        self.assertIsNone(status["auto_switch"]["fallback_candidate"])
        due = pool.pick_calibration_candidate(accounts)
        self.assertEqual(due["id"], "due")
        self.assertEqual(due["projected_weekly_resets_at"], NOW + 300)
        self.assertEqual(due["effective_secondary_remaining"], 0)
        self.assertEqual(pool.get_runtime("due")["secondary_resets_at"], observed)
        self.assertEqual(pool.pick_calibration_candidate(accounts, exclude_ids={"due"})["id"], "later")
        self.assertIsNone(pool.pick_calibration_candidate(accounts, min_remaining_percent=20))
        # Just one assumed reset plus one verified abundant standby is enough for surplus.
        pool.update_runtime("later", {"paused": True, "resets_at": NOW + 3600})
        self.assertEqual(pool.pick_auto_switch_candidate(accounts)["id"], "rich")
        self.assertEqual(pool.pick_auto_switch_candidate(accounts, exclude_ids={"due"})["id"], "low")
        self.assertIsNone(pool.pick_calibration_candidate(accounts, exclude_ids={"due"}))

    def test_proactive_switch_requires_verified_ready_and_one_hour_advantage(self) -> None:
        (self.root / "auth.json").write_text('{"token":"dummy"}', encoding="utf-8")
        accounts = [{"id": aid, "codex_home": str(self.root)} for aid in ("a", "b")]
        pool = self.client.account_pool
        pool.set_active_account("a", accounts)
        pool.update_runtime("b", {
            "primary_remaining_percent": 8, "secondary_remaining_percent": 50, "secondary_resets_at": NOW + 3600,
        })
        snapshot = {"account_id": "a", "primary": {"remaining_percent": 80},
                    "secondary": {"remaining_percent": 50, "resets_at": NOW + 7200}}
        candidate = pool.pick_auto_switch_candidate(accounts)
        kwargs = {"min_remaining_percent": 5, "now_ts": NOW}
        self.assertTrue(pool.proactive_switch_ready("a", snapshot, candidate, **kwargs))
        self.assertFalse(pool.proactive_switch_ready("a", snapshot, candidate, proactive_earliest_reset=False, **kwargs))
        for patch in ({"weekly_resets_at": NOW + 3601}, {"primary_estimated_reset": True},
                      {"switch_group": "assumed_reset"}, {"switch_group": "low_weekly_warning"}):
            self.assertFalse(pool.proactive_switch_ready("a", snapshot, {**candidate, **patch}, **kwargs))

        args = {"rotation_enabled": True, "active_quota_snapshot": snapshot, "in_flight_turns": 1}
        self.assertEqual(pool.build_status(accounts, **args)["auto_switch"]["status"], "watching")
        args["proactive_earliest_reset"] = True
        self.assertEqual(pool.build_status(accounts, **args)["auto_switch"]["status"], "waiting_idle")
        strict = pool.build_status(accounts, **args, effective_min_remaining_percent=8)
        self.assertEqual(strict["auto_switch"]["low_quota_threshold_percent"], 5)
        self.assertEqual(strict["auto_switch"]["effective_low_quota_threshold_percent"], 8)
        self.assertEqual(strict["accounts"][1]["switch_group"], "five_hour_limited")
        self.assertIsNone(strict["best_account_id"])
        drain = pool.build_status(accounts, **args, effective_min_remaining_percent=0)
        self.assertFalse(drain["auto_switch"]["proactive_earliest_reset"])
        self.assertEqual(drain["auto_switch"]["status"], "watching")

    def test_auto_switch_preserves_weekly_exhaustion_and_requires_five_hour_evidence(self) -> None:
        (self.root / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
        accounts = [{"id": aid, "codex_home": str(self.root)} for aid in ("a", "b")]
        pool = self.client.account_pool
        pool.set_active_account("a", accounts)
        primary = {
            "primary_remaining": 90, "primary_used": 10, "resets_at": NOW + 300,
            "plan_type": "plus", "paused": False, "reason": None,
        }
        pool.record_account_quota("b", **primary, secondary_remaining=0, secondary_resets_at=NOW + 600)
        pool.record_account_quota("b", **primary, secondary_remaining=None)
        self.assertEqual(pool.get_runtime("b")["secondary_remaining_percent"], 0)
        self.assertIsNone(pool.pick_auto_switch_candidate(accounts))
        self.assertIsNone(pool.pick_auto_switch_candidate(accounts, now_ts=NOW + 601))

        pool.record_account_quota("b", **primary, secondary_remaining=30, secondary_resets_at=NOW + 1000)
        self.assertEqual(pool.pick_auto_switch_candidate(accounts)["id"], "b")
        pool.update_runtime("b", {"primary_remaining_percent": None, "resets_at": None})
        self.assertIsNone(pool.pick_auto_switch_candidate(accounts))
        pool.update_runtime("b", {"primary_remaining_percent": 5})
        self.assertIsNone(pool.pick_auto_switch_candidate(accounts))
        pool.update_runtime("b", {"primary_remaining_percent": None, "resets_at": NOW - 1, "paused": True})
        self.assertEqual(pool.pick_auto_switch_candidate(accounts)["id"], "b")
        pool.update_runtime("b", {"primary_reset_trusted": False})
        self.assertIsNone(pool.pick_auto_switch_candidate(accounts))

    def test_auto_switch_status_always_includes_settings_and_persists_last_event(self) -> None:
        pool = self.client.account_pool
        self.assertEqual(pool.build_status(None, rotation_enabled=True)["auto_switch"], {
            "enabled": True, "proactive_earliest_reset": False, "status": "blocked_no_candidates",
            "low_quota_threshold_percent": 5, "effective_low_quota_threshold_percent": 5,
            "fallback_candidate": None, "upcoming_reset": None,
            "reason_code": "no_eligible_candidates", "cooldown_until": None, "next_candidate": None,
            "last_event": None,
        })
        self.assertEqual(pool.build_status(None, rotation_enabled=False)["auto_switch"]["status"], "disabled")
        (self.root / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
        accounts = [{"id": aid, "codex_home": str(self.root)} for aid in ("a", "b")]
        pool.set_active_account("a", accounts)
        pool.update_runtime("b", {
            "primary_remaining_percent": 90, "secondary_remaining_percent": 75,
            "resets_at": NOW + 300, "secondary_resets_at": NOW + 600,
        })
        watching = pool.build_status(accounts, rotation_enabled=True)["auto_switch"]
        self.assertEqual(watching["status"], "watching")
        self.assertEqual(watching["next_candidate"], {
            "account_id": "b", "label": "b", "email": None, "weekly_resets_at": NOW + 600,
            "five_hour_resets_at": NOW + 300, "selection_reason": "only_candidate",
            "weekly_remaining_percent": 75, "tier": "normal", "switch_group": "ready",
        })
        waiting = pool.build_status(
            accounts,
            rotation_enabled=True,
            proactive_earliest_reset=True,
            in_flight_turns=1,
            now_ts=NOW,
            active_quota_snapshot={
                "available": True, "account_id": "a",
                "primary": {"remaining_percent": 80},
                "secondary": {"remaining_percent": 80, "resets_at": NOW + 7200},
            },
        )
        self.assertEqual(waiting["auto_switch"]["status"], "waiting_idle")
        pool.record_auto_switch_event("quota_blocked", "blocked", "no_eligible_candidates")
        pool.mark_auto_rotated(now_ts=NOW)
        reloaded_pool = type(pool)(pool._path)
        cooldown = reloaded_pool.build_status(accounts, rotation_enabled=True)["auto_switch"]
        self.assertEqual(cooldown["status"], "cooldown")
        self.assertEqual(cooldown["cooldown_until"], NOW + 60)
        self.assertEqual(cooldown["last_event"], {
            "trigger": "quota_blocked", "at": NOW, "target_account_id": None, "target_label": None,
            "target_email": None, "outcome": "blocked", "reason_code": "no_eligible_candidates",
        })
        recovered = reloaded_pool.build_status(accounts, rotation_enabled=True, now_ts=NOW + 60)["auto_switch"]
        self.assertEqual(recovered["status"], "watching")
        self.assertIsNone(recovered["cooldown_until"])

    def test_5_percent_keeps_running_turn_and_withdraws_queued_job_to_antigravity(self) -> None:
        self.client.agy_quota_provider = lambda: {"status": "healthy"}
        reset_ts = NOW + 7200
        self.client._jobs["job-running"] = {
            "job_id": "job-running",
            "status": "running",
            "turn_started": True,
            "cwd": str(self.root),
            "prompt": "Already running",
            "allowed_paths": ["a.py"],
            "steps": [],
            "started_at": 0.0,
        }
        self.client._jobs["job-queued"] = {
            "job_id": "job-queued",
            "status": "running",
            "turn_started": False,
            "cwd": str(self.root),
            "prompt": "Scheduled next",
            "allowed_paths": ["b.py"],
            "steps": [],
            "started_at": 0.0,
        }
        self.client._in_flight_turns = 1
        self.client._quota_cache = (
            0.0,
            {
                "available": True,
                "mode": "chatgpt_official",
                "ordinary_usage_allowed": True,
                "primary": {"used_percent": 95, "remaining_percent": 5, "window_minutes": 300, "resets_at": reset_ts},
                "secondary": {"used_percent": 20, "remaining_percent": 80, "window_minutes": 10080, "resets_at": NOW + 86400},
                "reset_credits_available": 1,
                "fetched_at": NOW,
            },
        )
        guard = self.client.evaluate_quota_guard()
        self.assertTrue(guard["paused"])
        # Running job stays running; queued job is withdrawn and handed back to Antigravity!
        self.assertEqual(self.client._jobs["job-running"]["status"], "running")
        self.assertEqual(self.client._jobs["job-queued"]["status"], "withdrawn_to_antigravity")
        self.assertTrue(self.client._jobs["job-queued"]["handback_to_antigravity"])
        self.assertEqual(self.client._jobs["job-queued"]["resets_at"], reset_ts)

    def test_usage_limit_error_parses_reset_time_and_builds_handback(self) -> None:
        self.client.agy_quota_provider = lambda: {"status": "healthy"}
        from codex_mcp.account_pool import is_usage_limit_error, parse_usage_limit_reset_hint

        err = {
            "message": "You've hit your usage limit. Upgrade to Pro or try again at 5:21 AM.",
            "codexErrorInfo": "usageLimitExceeded",
        }
        self.assertTrue(is_usage_limit_error(err))
        parsed = parse_usage_limit_reset_hint(err["message"], now_ts=NOW)
        self.assertIsNotNone(parsed)
        self.assertGreater(parsed, NOW)

        self.client._jobs["job-q"] = {
            "job_id": "job-q",
            "status": "running",
            "turn_started": False,
            "cwd": str(self.root),
            "prompt": "Queued work",
            "allowed_paths": [],
            "steps": [],
            "started_at": 0.0,
        }
        exc = self.client._handle_usage_limit_error(err, partial_output="partial step done")
        self.assertIn("CODEX_QUOTA_HANDBACK", str(exc))
        self.assertIn("Partial output preserved", str(exc))
        self.assertEqual(self.client._jobs["job-q"]["status"], "withdrawn_to_antigravity")

    def test_multi_account_import_rotation_and_env_isolation(self) -> None:
        # Prepare two isolated CODEX_HOME dirs with dummy auth.json files.
        acc1_dir = self.root / "codex-acc1"
        acc2_dir = self.root / "codex-acc2"
        acc1_dir.mkdir()
        acc2_dir.mkdir()
        (acc1_dir / "auth.json").write_text('{"tokens":{"access_token":"dummy1"}}', encoding="utf-8")
        (acc2_dir / "auth.json").write_text('{"tokens":{"access_token":"dummy2"}}', encoding="utf-8")

        self.client.set_prefs({
            "account_rotation_enabled": True,
            "codex_accounts": [
                {"id": "acc-1", "label": "Primary Plus", "codex_home": str(acc1_dir), "enabled": True},
                {"id": "acc-2", "label": "Backup Plus", "codex_home": str(acc2_dir), "enabled": True},
            ],
        })
        self.client.switch_account("acc-1")
        self.assertEqual(self.client._build_env().get("CODEX_HOME"), str(acc1_dir))
        self.client.account_pool.update_runtime("acc-2", {"primary_remaining_percent": 50, "secondary_remaining_percent": 70})

        # Trigger 5% on acc-1 -> guard marks acc-1 paused & ready to rotate to acc-2!
        reset_ts = NOW + 7200
        self.client._quota_cache = (
            0.0,
            {
                "available": True,
                "mode": "chatgpt_official",
                "ordinary_usage_allowed": True,
                "primary": {"used_percent": 96, "remaining_percent": 4, "window_minutes": 300, "resets_at": reset_ts},
                "secondary": {"used_percent": 10, "remaining_percent": 90, "window_minutes": 10080, "resets_at": NOW + 86400},
                "reset_credits_available": 1,
                "fetched_at": NOW,
            },
        )
        guard = self.client.evaluate_quota_guard()
        self.assertTrue(guard["paused"])
        self.assertTrue(guard["can_rotate"])
        self.assertEqual(guard["next_available_account"], "acc-2")

        # When _ensure_codex_enabled runs with 0 in-flight turns, it auto-rotates to acc-2 instead of blocking!
        self.client._ensure_codex_enabled(self.client.get_prefs())
        pool = self.client.get_accounts_status()
        self.assertEqual(pool["active_account_id"], "acc-2")
        self.assertEqual(self.client._build_env().get("CODEX_HOME"), str(acc2_dir))
        acc1_state = next(a for a in pool["accounts"] if a["id"] == "acc-1")
        self.assertTrue(acc1_state["paused"])
        self.assertEqual(acc1_state["resets_at"], reset_ts)

        previous = self.client._global_runtime()
        previous.in_flight_turns = 1
        generation = previous.connection_generation
        switched = self.client.switch_account("acc-1")["pool"]
        self.assertEqual(switched["active_account_id"], "acc-1")
        self.assertEqual(switched["routing_revision"], pool["routing_revision"] + 1)
        self.assertEqual(previous.connection_generation, generation)
        self.assertEqual(previous.in_flight_turns, 1)
        self.client._release_turn(runtime=previous)
        self.assertEqual(previous.in_flight_turns, 0)

    def test_app_adopt_session_migrates_temp_disable_override(self) -> None:
        import run_server

        self.client.set_prefs({"codex_enabled": False}, session_key="conv-temp123456")
        adopted = run_server._call_tool(
            self.client,
            "agy-codex-app-adopt-session",
            {"session_key": "perm-chat-uuid-001", "adopt_session_key": "conv-temp123456"},
        )
        self.assertIs(adopted["codex_enabled"], False)
        self.assertTrue(adopted["has_session_override"])
        self.assertEqual(adopted["prefs_scope"], "session")
        # Temp key is cleaned up and permanent key retains codex_enabled=False.
        self.assertFalse(self.client.get_prefs(session_key="conv-temp123456")["has_session_override"])
        self.assertIs(self.client.get_prefs(session_key="perm-chat-uuid-001")["codex_enabled"], False)

    def test_multi_account_priority_rotation_and_rotate_next_tool(self) -> None:
        import run_server

        dirs = {}
        for acc_id in ("acc-a", "acc-b", "acc-c"):
            d = self.root / f"codex-{acc_id}"
            d.mkdir()
            (d / "auth.json").write_text(f'{{"tokens":{{"access_token":"tok-{acc_id}"}}}}', encoding="utf-8")
            dirs[acc_id] = d

        self.client.set_prefs({
            "account_rotation_enabled": True,
            "codex_accounts": [
                {"id": "acc-a", "label": "Backup P2", "codex_home": str(dirs["acc-a"]), "enabled": True, "priority": 2},
                {"id": "acc-b", "label": "Main P1-A", "codex_home": str(dirs["acc-b"]), "enabled": True, "priority": 1},
                {"id": "acc-c", "label": "Main P1-B", "codex_home": str(dirs["acc-c"]), "enabled": True, "priority": 1},
            ],
        })
        self.client.switch_account("acc-a")

        for account_id in dirs:
            self.client.account_pool.update_runtime(account_id, {"primary_remaining_percent": 90, "secondary_remaining_percent": 60})
        # Rotating from P2 acc-a prefers P1 peer acc-b first.
        r1 = run_server._call_tool(self.client, "codex-app-accounts-switch", {"account_id": "__next__"})
        self.assertEqual(r1["active_account"]["id"], "acc-b")

        # Rotating from P1 acc-b rotates round-robin to tied P1 peer acc-c (not P2 acc-a).
        r2 = run_server._call_tool(self.client, "codex-app-accounts-switch", {"account_id": "__next__"})
        self.assertEqual(r2["active_account"]["id"], "acc-c")

        # Promote acc-a to P1 via codex-app-accounts-remove(priority=1) without deleting it.
        upd = run_server._call_tool(self.client, "codex-app-accounts-remove", {"account_id": "acc-a", "priority": 1})
        acc_a = next(a for a in upd["pool"]["accounts"] if a["id"] == "acc-a")
        self.assertEqual(acc_a["priority"], 1)
        self.assertEqual(upd["pool"]["total_accounts"], 3)

        # Now acc-a is also P1, so rotating next from acc-c wraps round-robin to acc-a!
        r3 = run_server._call_tool(self.client, "codex-app-accounts-switch", {"account_id": "__next__"})
        self.assertEqual(r3["active_account"]["id"], "acc-a")

    def test_passive_reset_estimation_jwt_identity_best_picker_and_cooldown(self) -> None:
        import base64
        import json
        import run_server

        def make_jwt(claims: dict) -> str:
            hdr = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode().rstrip("=")
            body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
            return f"{hdr}.{body}.sig-secret-token"

        d1 = self.root / "codex-p1"
        d2 = self.root / "codex-p2"
        d3 = self.root / "codex-p3"
        for d in (d1, d2, d3):
            d.mkdir()
        (d1 / "auth.json").write_text(
            json.dumps({
                "tokens": {
                    "access_token": "SECRET-DO-NOT-EXPOSE-1",
                    "id_token": make_jwt({"email": "main@example.com", "https://api.openai.com/auth": {"chatgpt_plan_type": "plus"}}),
                }
            }),
            encoding="utf-8",
        )
        (d2 / "auth.json").write_text(
            json.dumps({
                "tokens": {
                    "access_token": "SECRET-DO-NOT-EXPOSE-2",
                    "id_token": make_jwt({"email": "backup@example.com", "https://api.openai.com/auth": {"chatgpt_plan_type": "pro"}}),
                }
            }),
            encoding="utf-8",
        )
        (d3 / "auth.json").write_text(
            json.dumps({"tokens": {"access_token": "SECRET-DO-NOT-EXPOSE-3"}}),
            encoding="utf-8",
        )

        self.client.set_prefs({
            "account_rotation_enabled": True,
            "codex_accounts": [
                {"id": "acc-1", "label": "Main", "codex_home": str(d1), "enabled": True, "priority": 1},
                {"id": "acc-2", "label": "Backup", "codex_home": str(d2), "enabled": True, "priority": 2},
                {"id": "acc-3", "label": "WeeklyZero", "codex_home": str(d3), "enabled": True, "priority": 1},
            ],
        })
        self.client.switch_account("acc-1")

        # acc-2 was exhausted earlier, but its resets_at is in the past -> passively estimated as reset (100%)!
        self.client.account_pool.record_account_quota(
            "acc-2",
            primary_remaining=0,
            primary_used=100,
            secondary_remaining=75,
            secondary_used=25,
            secondary_resets_at=NOW + 3 * 86400,
            reset_credits_available=2,
            resets_at=NOW - 120,
            plan_type="pro",
            paused=True,
            reason="5h_quota_low",
            triggered_at=NOW - 7200,
        )
        # acc-3 has 5h=90% but 7d=0% (weekly exhausted before reset) -> must be skipped!
        self.client.account_pool.record_account_quota(
            "acc-3",
            primary_remaining=90,
            primary_used=10,
            secondary_remaining=0,
            secondary_used=100,
            secondary_resets_at=NOW + 2 * 86400,
            reset_credits_available=0,
            resets_at=NOW + 3600,
            plan_type="plus",
            paused=False,
            reason=None,
        )

        status = self.client.get_accounts_status()
        raw_dump = json.dumps(status)
        self.assertNotIn("SECRET-DO-NOT-EXPOSE", raw_dump)
        self.assertNotIn("sig-secret-token", raw_dump)

        acc1 = next(a for a in status["accounts"] if a["id"] == "acc-1")
        acc2 = next(a for a in status["accounts"] if a["id"] == "acc-2")
        acc3 = next(a for a in status["accounts"] if a["id"] == "acc-3")
        self.assertEqual(acc1["email"], "main@example.com")
        self.assertEqual(acc1["plan_type"], "plus")
        self.assertEqual(acc2["email"], "backup@example.com")
        self.assertTrue(acc2["primary_estimated_reset"])
        self.assertEqual(acc2["effective_primary_remaining"], 100.0)
        self.assertFalse(acc2["paused"])
        self.assertTrue(acc3["weekly_exhausted"])
        self.assertEqual(status["best_account_id"], "acc-2")

        # __best__ switches straight to acc-2 (estimated reset 100%), skipping weekly-exhausted acc-3!
        best_res = run_server._call_tool(self.client, "codex-app-accounts-switch", {"account_id": "__best__"})
        self.assertEqual(best_res["active_account"]["id"], "acc-2")

        # Anti-flap cooldown blocks a second immediate auto-rotation within 60s.
        self.client.account_pool.mark_auto_rotated(now_ts=NOW)
        self.assertFalse(self.client.account_pool.can_auto_rotate(now_ts=NOW + 10))
        self.assertTrue(self.client.account_pool.can_auto_rotate(now_ts=NOW + 61))

    def test_browser_oauth_login_auto_registers_deduplicates_and_cancels(self) -> None:
        import base64
        import io
        import json
        import threading
        import time as _time
        import run_server

        def make_jwt(claims: dict) -> str:
            hdr = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode().rstrip("=")
            body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
            return f"{hdr}.{body}.sig"

        # Redirect profiles_root inside temp workspace so tests never touch ~/.codex-mcp-accounts.
        self.client.account_pool._profiles_root = self.root / "profiles"
        fake_exe = self.root / "fake-codex.exe"
        fake_exe.write_text("", encoding="utf-8")
        self.client._resolved_exe = str(fake_exe)

        class FakeLoginProc:
            def __init__(self, env: dict[str, str], finish_event: threading.Event | None = None) -> None:
                self._env = env
                self._finish = finish_event
                self._terminated = False
                self.stdout = io.StringIO(
                    "Starting local login server on http://localhost:1455\n"
                    "Navigate to: https://auth.openai.com/oauth/authorize?client_id=app_test&state=xyz\n"
                )

            def wait(self, timeout: float | None = None) -> int:
                if self._finish is not None:
                    self._finish.wait(timeout=timeout or 5.0)
                    return -15 if self._terminated else 0
                codex_home = Path(self._env["CODEX_HOME"])
                (codex_home / "auth.json").write_text(
                    json.dumps({
                        "tokens": {
                            "access_token": "fresh-tok",
                            "id_token": make_jwt({
                                "email": "oauth-user@gmail.com",
                                "https://api.openai.com/auth": {"chatgpt_plan_type": "plus"},
                            }),
                        }
                    }),
                    encoding="utf-8",
                )
                return 0

            def terminate(self) -> None:
                self._terminated = True
                if self._finish is not None:
                    self._finish.set()

            def kill(self) -> None:
                self.terminate()

        # 1. Start browser login -> extracts auth_url & auto-registers new account by email.
        with mock.patch("codex_mcp.client.subprocess.Popen", side_effect=lambda cmd, **kw: FakeLoginProc(kw["env"])):
            started = run_server._call_tool(self.client, "codex-app-accounts-import", {"browser_login": True})
        self.assertTrue(started["ok"])
        deadline = _time.monotonic() + 3.0
        while _time.monotonic() < deadline:
            st = self.client.get_accounts_status()
            if not st["pending_login"]["active"]:
                break
            _time.sleep(0.02)
        st = self.client.get_accounts_status()
        self.assertEqual(st["pending_login"]["status"], "completed")
        self.assertEqual(st["pending_login"]["completed_account_label"], "oauth-user@gmail.com")
        self.assertFalse(st["pending_login"]["updated_existing"])
        added = next(a for a in st["accounts"] if a.get("email") == "oauth-user@gmail.com")
        self.assertEqual(added["plan_type"], "plus")
        count_after_first = st["total_accounts"]

        # 2. Re-login with the same email updates existing profile in-place (no duplicate).
        with mock.patch("codex_mcp.client.subprocess.Popen", side_effect=lambda cmd, **kw: FakeLoginProc(kw["env"])):
            run_server._call_tool(self.client, "codex-app-accounts-import", {"browser_login": True})
        deadline = _time.monotonic() + 3.0
        while _time.monotonic() < deadline:
            st2 = self.client.get_accounts_status()
            if not st2["pending_login"]["active"]:
                break
            _time.sleep(0.02)
        st2 = self.client.get_accounts_status()
        self.assertEqual(st2["total_accounts"], count_after_first)
        self.assertTrue(st2["pending_login"]["updated_existing"])

        # 3. Cancel an in-progress login cleanly terminates subprocess and cleans staging dir.
        gate = threading.Event()
        with mock.patch("codex_mcp.client.subprocess.Popen", side_effect=lambda cmd, **kw: FakeLoginProc(kw["env"], gate)):
            live = run_server._call_tool(self.client, "codex-app-accounts-import", {"browser_login": True})
            self.assertTrue(live["login"]["active"])
            self.assertIn("https://auth.openai.com/oauth/authorize", live["login"]["auth_url"])
            cancelled = run_server._call_tool(self.client, "codex-app-accounts-import", {"cancel_login": True})
            self.assertFalse(cancelled["login"]["active"])
            self.assertEqual(cancelled["login"]["status"], "cancelled")

    def test_ui_bundle_chunk_reload_matches_meta_hash(self) -> None:
        import re as _re
        import run_server

        first = run_server._call_tool(self.client, "agy-codex-app-health", {"ui_bundle": "sidebar", "chunk_index": 0})
        self.assertTrue(first["ok"])
        self.assertEqual(first["ui_bundle"], "sidebar")
        self.assertGreaterEqual(first["total_chunks"], 1)
        chunks = [first["chunk"]]
        for idx in range(1, first["total_chunks"]):
            nxt = run_server._call_tool(self.client, "agy-codex-app-health", {"ui_bundle": "sidebar", "chunk_index": idx})
            self.assertEqual(nxt["build_hash"], first["build_hash"])
            chunks.append(nxt["chunk"])
        joined = "".join(chunks)
        self.assertGreater(len(joined), 10000)

        html = (run_server.UI_DIST_DIR / "sidebar.html").read_text(encoding="utf-8")
        meta = _re.search(r'name="codex-ui-hash"\s+content="([0-9a-f]{12})"', html)
        self.assertIsNotNone(meta)
        self.assertEqual(meta.group(1), first["build_hash"])
