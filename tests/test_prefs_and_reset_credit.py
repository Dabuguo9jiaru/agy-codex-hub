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
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:legacy")
        self.client.set_prefs({"quota_exhausted_behavior": "auto_handback"})
        self.assertEqual(self.client.get_prefs("chat:legacy")["quota_exhausted_behavior"], "ask_user")
        self.assertEqual(self.client.get_prefs("chat:new")["quota_exhausted_behavior"], "auto_handback")
        with self.assertRaises(ValueError):
            self.client.set_prefs({"quota_exhausted_behavior": "pause_everything"})

    def test_defaults_merging_and_persistence(self) -> None:
        fields = SESSION_PREF_FIELDS | ACCOUNT_PREF_FIELDS
        defaults = {
            **{key: DEFAULT_PREFS[key] for key in fields},
            "primary_model": "gpt-6.2-sol", "effective_mode": "auto",
            "prefs_scope": "global", "session_key": None,
            "has_session_override": False, "session_override_count": 0,
        }
        self.assertEqual(self.client.get_prefs(), defaults)
        self.assertEqual(read_prefs(self.prefs_path), {
            key: value for key, value in defaults.items() if key not in {"primary_model", "effective_mode"}
        })
        self.assertFalse(self.prefs_path.exists())

        self.client.set_prefs({
            "delegation_strategy": "codex_first",
            "mode": "manual",
            "manual_model": "gpt-6.2-astra",
            "orchestration_note": "终审前先检查测试",
            "auto_effort_by_stage": {"execute": "max"},
        })
        updated = self.client.set_prefs({
            "auto_effort_by_stage": {"review": "ultra"},
            "reset_credit_policy": {"min_5h_remaining_percent": 100, "max_hours_to_weekly_reset": 0},
        })
        self.assertEqual(updated["delegation_strategy"], "codex_first")
        self.assertEqual(updated["auto_effort_by_stage"], {"plan": "medium", "execute": "max", "review": "ultra"})
        self.assertEqual(updated["reset_credit_policy"], {
            **defaults["reset_credit_policy"], "min_5h_remaining_percent": 100, "max_hours_to_weekly_reset": 0,
        })
        self.assertEqual(updated["primary_model"], "gpt-6.2-astra")
        self.assertEqual(updated["effective_mode"], "manual")
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved, {key: updated[key] for key in fields} | {"schema_version": 3, "session_overrides": {}})
        self.assertEqual(saved["orchestration_note"], "终审前先检查测试")
        new_client = CodexAppServerClient(sys.executable)
        self.addCleanup(new_client.shutdown)
        self.assertEqual(new_client.get_prefs(), updated)
        self.assertEqual(new_client.set_prefs({key: DEFAULT_PREFS[key] for key in SESSION_PREF_FIELDS} | {
            "reset_credit_policy": DEFAULT_PREFS["reset_credit_policy"],
        }), defaults)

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

    def test_proactive_auto_switch_preference_is_global_and_survives_master_disable(self) -> None:
        for version in (1, 2, 3):
            with self.subTest(version=version):
                self.prefs_path.write_text(json.dumps({"schema_version": version}), encoding="utf-8")
                self.assertIs(self.client.get_prefs()["account_rotation_enabled"], True)
                self.assertIs(self.client.get_prefs()["account_proactive_earliest_reset"], False)
        self.client.set_prefs({"account_proactive_earliest_reset": True})
        self.client.set_prefs({"account_rotation_enabled": False})
        prefs = read_prefs(self.prefs_path, session_key="chat:one")
        self.assertIs(prefs["account_rotation_enabled"], False)
        self.assertIs(prefs["account_proactive_earliest_reset"], True)
        with self.assertRaisesRegex(ValueError, "globally"):
            self.client.set_prefs({"account_proactive_earliest_reset": False}, session_key="chat:one")
        with self.assertRaises(ValueError):
            self.client.set_prefs({"account_proactive_earliest_reset": 1})
        self.assertIs(self.client.get_prefs()["account_proactive_earliest_reset"], True)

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
                self.assertIs(prefs["codex_enabled"], True)
                self.assertEqual(prefs["session_override_count"], 0)
                self.assertEqual(prefs["auto_effort_by_stage"], expected)
                self.assertEqual(prefs["auto_primary_model"], "legacy-sol")
                self.assertEqual(prefs["reset_credit_policy"]["min_reset_credits_reserve"], 3)
                self.assertNotIn("auto_effort_by_tier", prefs)
                self.assertEqual(self.prefs_path.read_text(encoding="utf-8"), original)

                write_prefs(self.prefs_path, {"orchestration_note": "Save changes"})
                saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["schema_version"], 3)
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
        self.assertIs(prefs["codex_enabled"], True)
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
        self.assertEqual(saved["schema_version"], 3)
        self.assertEqual(saved["project_overrides"], legacy_projects)
        self.assertEqual(saved["session_overrides"]["legacy-session"]["mode"], "auto")
        self.assertNotIn("project_overrides", self.client.get_prefs("legacy-session"))

    def test_invalid_disk_schemas_fail_closed(self) -> None:
        for document in (
            {"auto_effort_by_tier": {}, "auto_effort_by_stage": {}},
            {"schema_version": 2, "auto_effort_by_tier": {}, "auto_effort_by_stage": {}},
            {"schema_version": 2, "auto_effort_by_tier": {}},
            {"schema_version": 3, "auto_effort_by_tier": {}, "auto_effort_by_stage": {}},
            {"schema_version": 4},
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

    def test_session_follows_global_until_first_write_and_after_reset(self) -> None:
        key, other = "chat:one", "chat:two"
        initial = self.client.get_prefs(f" {key} ")
        self.assertIs(initial["codex_enabled"], True)
        self.assertEqual(initial["session_key"], key)
        self.assertEqual(initial["prefs_scope"], "global")
        self.assertEqual(self.client.set_prefs({}, session_key=key), initial)
        self.assertFalse(self.prefs_path.exists())

        global_updates = {
            "codex_enabled": False,
            "delegation_strategy": "codex_first",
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
            "delegation_strategy": "balanced",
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
        self.assertEqual(effective["session_override_count"], 2)
        self.assertEqual(effective["delegation_strategy"], "balanced")
        self.assertEqual(effective["auto_primary_model"], "global-sol")
        self.assertEqual(effective["auto_review_model"], "")
        self.assertFalse(effective["block_high_cost_models"])
        self.assertEqual(effective["orchestration_note"], "")
        self.assertEqual(effective["auto_effort_by_stage"], {"plan": "low", "execute": "max", "review": "xhigh"})
        self.assertEqual(effective["reset_credit_policy"], global_prefs["reset_credit_policy"])
        self.assertTrue(effective["auto_check_update"])
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["session_overrides"], {
            key: {field: effective[field] for field in SESSION_PREF_FIELDS},
            other: {field: global_prefs[field] for field in SESSION_PREF_FIELDS} | {"mode": "manual"},
        })

        self.client.set_prefs({
            "auto_primary_model": "later-sol", "auto_effort_by_stage": {"plan": "ultra", "execute": "high"},
            "auto_check_update": False, "reset_credit_policy": {"min_reset_credits_reserve": 3},
        })
        changed_global = self.client.get_prefs("chat:new")
        self.assertIs(changed_global["codex_enabled"], False)
        self.assertEqual(changed_global["auto_primary_model"], "later-sol")
        unchanged_session = self.client.get_prefs(key)
        for field in SESSION_PREF_FIELDS:
            self.assertEqual(unchanged_session[field], effective[field], field)
        self.assertFalse(unchanged_session["auto_check_update"])
        self.assertEqual(unchanged_session["reset_credit_policy"]["min_reset_credits_reserve"], 3)
        self.client.set_prefs({"codex_enabled": True})
        self.assertIs(self.client.get_prefs(other)["codex_enabled"], False)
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

    def test_adopt_session_override_moves_temp_source_and_preserves_existing_target(self) -> None:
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
        self.assertEqual(saved["schema_version"], 3)
        self.assertNotIn(source_new, saved["session_overrides"])

        # Existing permanent override is preserved while stale temporary conv-* entry is cleaned up.
        source_stale = "conv-stale"
        target_existing = "chat:existing"
        existing_prefs = write_prefs(self.prefs_path, {"orchestration_note": "KeepMe"}, session_key=target_existing)
        write_prefs(self.prefs_path, {"orchestration_note": "Temp", "codex_enabled": False}, session_key=source_stale)
        preserved = adopt_session_override(self.prefs_path, source_key=source_stale, target_key=target_existing)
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

    def test_concurrent_process_saves_keep_both_session_snapshots(self) -> None:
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
            key: {field: DEFAULT_PREFS[field] for field in SESSION_PREF_FIELDS} | {"orchestration_note": key}
            for key in sessions
        })

    def test_list_models_exposes_current_preferences(self) -> None:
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
        self.client.set_prefs({"auto_primary_model": "first-sol"}, session_key="chat:one")
        self.client.set_prefs({"auto_primary_model": "second-sol"}, session_key="chat:two")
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
        with self.assertRaisesRegex(ValueError, "high-cost model"):
            self.client.ask(**ask)
        self.assertEqual(self.client.ask(**ask, allow_high_cost_model=True)["model"], "primary-astra")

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


class TestTiboResetMonitor(unittest.TestCase):
    def test_syndication_rss_classification_and_dismiss(self) -> None:
        from codex_mcp.tibo_monitor import TiboResetMonitor, classify_reset_post

        self.assertTrue(classify_reset_post("We just rolled out a global Codex rate limit reset for Plus users!"))
        self.assertTrue(classify_reset_post("Granting banked reset credits for weekly usage limits."))
        self.assertFalse(classify_reset_post("Shipping a small UI typography tweak today."))

        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "tibo-cache.json"
            rss_body = f"""<?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0"><channel>
              <item>
                <title>Global Codex rate limit reset is live now for all Plus and Pro accounts!</title>
                <link>https://xcancel.com/thsottiaux/status/1999999999999</link>
                <guid>1999999999999</guid>
                <pubDate>Tue, 08 Dec 2026 18:00:00 GMT</pubDate>
              </item>
              <item>
                <title>Great coffee this morning</title>
                <link>https://xcancel.com/thsottiaux/status/1999999999998</link>
                <guid>1999999999998</guid>
                <pubDate>Tue, 08 Dec 2026 17:00:00 GMT</pubDate>
              </item>
            </channel></rss>"""

            def fake_fetch(_url: str, _timeout: float) -> str:
                return rss_body

            with mock.patch("codex_mcp.tibo_monitor.time.time", return_value=1796754000):
                mon = TiboResetMonitor(cache_path, fetcher=fake_fetch)
                status = mon.get_status(enabled=True, force=True)
                self.assertTrue(status["ok"])
                self.assertTrue(status["has_alert"])
                self.assertEqual(status["latest_reset_post"]["id"], "1999999999999")
                self.assertEqual(status["latest_reset_post"]["url"], "https://x.com/thsottiaux/status/1999999999999")
                self.assertEqual(status["tibo_says"], "reset_now")
                self.assertIsNotNone(status["last_reset_at"])
                self.assertIsNotNone(status["predicted_next_reset_at"])
                self.assertEqual(status["prediction_basis"], "cadence_estimate")
                self.assertGreater(status["predicted_next_reset_at"], status["last_reset_at"])
                self.assertTrue(status["reset_explanation_zh"])
                self.assertEqual(status["lookback_hours"], 24)
                self.assertEqual(status["poll_interval_hours"], 3.0)
                self.assertEqual(status["scanned_recent_count"], 2)

                # Verify r.jina.ai Markdown timeline parser works when RSS/syndication fail.
                from codex_mcp.tibo_monitor import parse_feed_payload

                md_body = (
                    "Posts\n[2h](https://x.com/thsottiaux/status/2000000000001) "
                    "Rolling out a Codex weekly rate limit reset right now!\n"
                    "[5h](https://x.com/thsottiaux/status/2000000000002) Nice weekend.\n"
                )
                parsed_md = parse_feed_payload(md_body)
                self.assertEqual(len(parsed_md), 2)
                self.assertEqual(parsed_md[0]["id"], "2000000000001")
                self.assertTrue(classify_reset_post(parsed_md[0]["text"]))

                # Dismissing hides the alert and persists across reloads.
                after = mon.dismiss("1999999999999", enabled=True)
                self.assertFalse(after["has_alert"])
                mon2 = TiboResetMonitor(cache_path, fetcher=fake_fetch)
                reloaded = mon2.get_status(enabled=True, force=False)
                self.assertFalse(reloaded["has_alert"])


class TestQuotaDrainHandbackAndMultiAccountRotation(ClientTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch("codex_mcp.client.time.time", return_value=NOW))
        self.enterContext(mock.patch("codex_mcp.account_pool.time.time", return_value=NOW))

    def test_auto_switch_ranks_resets_then_balances_priority_and_round_robin(self) -> None:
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
            (None, "priority", "b"),
        ):
            with self.subTest(reason=reason):
                candidate = pool.pick_auto_switch_candidate(accounts)
                self.assertEqual((candidate["id"], candidate["selection_reason"]), (selected_id, reason))
                if key:
                    pool.update_runtime("c", {key: late[key]})

        pool.update_runtime("c", early)
        self.assertEqual(self.client.rotate_next_account()["active_account"]["id"], "b")
        self.client.switch_account("a")
        self.assertEqual(self.client.switch_to_best_account()["active_account"]["id"], "b")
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
        self.assertEqual((candidate["id"], candidate["selection_reason"]), ("c", "highest_weekly_balance"))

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
        })
        waiting = pool.build_status(accounts, rotation_enabled=True, pending_rotation=True, in_flight_turns=1)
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
        self.client.account_pool.update_runtime("acc-2", {"primary_remaining_percent": 50})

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

        # Switching is blocked while a turn is in-flight to protect running work.
        self.client._in_flight_turns = 1
        with self.assertRaisesRegex(RuntimeError, "still running"):
            self.client.switch_account("acc-1")
        self.client._in_flight_turns = 0

    def test_app_adopt_session_migrates_temp_disable_override(self) -> None:
        import run_server

        self.client.set_prefs({"codex_enabled": False}, session_key="conv-temp123456")
        adopted = run_server._call_tool(
            self.client,
            "codex_app_adopt_session",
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

        # Rotating from P2 acc-a prefers P1 peer acc-b first.
        r1 = run_server._call_tool(self.client, "codex_app_accounts_switch", {"account_id": "__next__"})
        self.assertEqual(r1["active_account"]["id"], "acc-b")

        # Rotating from P1 acc-b rotates round-robin to tied P1 peer acc-c (not P2 acc-a).
        r2 = run_server._call_tool(self.client, "codex_app_accounts_switch", {"account_id": "__next__"})
        self.assertEqual(r2["active_account"]["id"], "acc-c")

        # Promote acc-a to P1 via codex_app_accounts_remove(priority=1) without deleting it.
        upd = run_server._call_tool(self.client, "codex_app_accounts_remove", {"account_id": "acc-a", "priority": 1})
        acc_a = next(a for a in upd["pool"]["accounts"] if a["id"] == "acc-a")
        self.assertEqual(acc_a["priority"], 1)
        self.assertEqual(upd["pool"]["total_accounts"], 3)

        # Now acc-a is also P1, so rotating next from acc-c wraps round-robin to acc-a!
        r3 = run_server._call_tool(self.client, "codex_app_accounts_switch", {"account_id": "__next__"})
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
        best_res = run_server._call_tool(self.client, "codex_app_accounts_switch", {"account_id": "__best__"})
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
            started = run_server._call_tool(self.client, "codex_app_accounts_import", {"browser_login": True})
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
            run_server._call_tool(self.client, "codex_app_accounts_import", {"browser_login": True})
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
            live = run_server._call_tool(self.client, "codex_app_accounts_import", {"browser_login": True})
            self.assertTrue(live["login"]["active"])
            self.assertIn("https://auth.openai.com/oauth/authorize", live["login"]["auth_url"])
            cancelled = run_server._call_tool(self.client, "codex_app_accounts_import", {"cancel_login": True})
            self.assertFalse(cancelled["login"]["active"])
            self.assertEqual(cancelled["login"]["status"], "cancelled")

    def test_ui_bundle_chunk_reload_matches_meta_hash(self) -> None:
        import re as _re
        import run_server

        first = run_server._call_tool(self.client, "codex_app_health", {"ui_bundle": "sidebar", "chunk_index": 0})
        self.assertTrue(first["ok"])
        self.assertEqual(first["ui_bundle"], "sidebar")
        self.assertGreaterEqual(first["total_chunks"], 1)
        chunks = [first["chunk"]]
        for idx in range(1, first["total_chunks"]):
            nxt = run_server._call_tool(self.client, "codex_app_health", {"ui_bundle": "sidebar", "chunk_index": idx})
            self.assertEqual(nxt["build_hash"], first["build_hash"])
            chunks.append(nxt["chunk"])
        joined = "".join(chunks)
        self.assertGreater(len(joined), 10000)

        html = (run_server.UI_DIST_DIR / "sidebar.html").read_text(encoding="utf-8")
        meta = _re.search(r'name="codex-ui-hash"\s+content="([0-9a-f]{12})"', html)
        self.assertIsNotNone(meta)
        self.assertEqual(meta.group(1), first["build_hash"])
