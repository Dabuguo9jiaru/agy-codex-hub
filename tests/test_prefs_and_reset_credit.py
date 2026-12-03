"""Unit tests for user preferences and official reset-credit tools."""

from concurrent.futures import ThreadPoolExecutor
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
from codex_mcp.prefs import DEFAULT_PREFS, PROJECT_PREF_FIELDS, normalize_project_key, read_prefs, write_prefs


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
    def test_defaults_merging_and_persistence(self) -> None:
        defaults = {
            **DEFAULT_PREFS, "primary_model": "gpt-6.2-sol", "effective_mode": "auto",
            "prefs_scope": "global", "scope_cwd": None,
            "has_project_override": False, "project_overrides_keys": [],
        }
        self.assertEqual(self.client.get_prefs(), defaults)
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
        self.assertEqual(saved, {key: updated[key] for key in DEFAULT_PREFS})
        self.assertEqual(saved["orchestration_note"], "终审前先检查测试")
        new_client = CodexAppServerClient(sys.executable)
        self.addCleanup(new_client.shutdown)
        self.assertEqual(new_client.get_prefs(), updated)
        self.assertEqual(new_client.set_prefs({key: DEFAULT_PREFS[key] for key in PROJECT_PREF_FIELDS} | {
            "reset_credit_policy": DEFAULT_PREFS["reset_credit_policy"],
        }), defaults)

    def test_v1_preferences_migrate_in_memory_and_are_saved_as_v2(self) -> None:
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
                self.assertEqual(prefs["schema_version"], 2)
                self.assertEqual(prefs["auto_effort_by_stage"], expected)
                self.assertEqual(prefs["auto_primary_model"], "legacy-sol")
                self.assertEqual(prefs["reset_credit_policy"]["min_reset_credits_reserve"], 3)
                self.assertNotIn("auto_effort_by_tier", prefs)
                self.assertEqual(self.prefs_path.read_text(encoding="utf-8"), original)

                write_prefs(self.prefs_path, {"orchestration_note": "Save changes"})
                saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["schema_version"], 2)
                self.assertEqual(saved["auto_effort_by_stage"], expected)
                self.assertNotIn("auto_effort_by_tier", saved)

        self.prefs_path.write_text('{"mode": "manual"}', encoding="utf-8")
        prefs = read_prefs(self.prefs_path)
        self.assertEqual(prefs["mode"], "manual")
        self.assertEqual(prefs["auto_effort_by_stage"], DEFAULT_PREFS["auto_effort_by_stage"])

    def test_invalid_disk_schemas_fail_closed(self) -> None:
        for document in (
            {"auto_effort_by_tier": {}, "auto_effort_by_stage": {}},
            {"schema_version": 2, "auto_effort_by_tier": {}, "auto_effort_by_stage": {}},
            {"schema_version": 2, "auto_effort_by_tier": {}},
            {"schema_version": 3},
            {"schema_version": True},
            {"schema_version": 2.0},
            {"schema_version": None},
            {"auto_effort_by_tier": {"medium_review": "invalid"}},
            {"schema_version": 1, "auto_effort_by_tier": {"unknown": "high"}},
            {"schema_version": 2, "project_overrides": []},
            {"schema_version": 2, "project_overrides": {"project": {"auto_check_update": True}}},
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
            {"delegation_strategy": "unknown"},
            {"manual_model": 42},
            {"manual_reasoning_effort": "extreme"},
            {"auto_primary_model": False},
            {"auto_review_model": None},
            {"orchestration_note": []},
            {"block_high_cost_models": 1},
            {"auto_effort_by_tier": {"complex_review": "high"}},
            {"auto_effort_by_stage": []},
            {"auto_effort_by_stage": {"review": "minimal"}},
            {"auto_effort_by_stage": {"unknown": "high"}},
            {"schema_version": 2},
            {"project_overrides": {}},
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
        self.assertEqual(self.client.get_prefs()["mode"], "manual")
        self.assertEqual(set(self.root.glob("codex-mcp-dev-prefs.json*")), {
            self.prefs_path, self.root / "codex-mcp-dev-prefs.json.lock",
        })

    def test_project_sparse_overrides_inherit_and_reset(self) -> None:
        global_updates = {
            "delegation_strategy": "codex_first",
            "auto_primary_model": "global-sol",
            "auto_review_model": "global-review",
            "auto_effort_by_stage": {"plan": "high", "execute": "max"},
            "block_high_cost_models": True,
            "orchestration_note": "Global guidance",
            "auto_check_update": True,
            "reset_credit_policy": {"min_reset_credits_reserve": 2},
        }
        self.client.set_prefs(global_updates)
        project = self.root / "Project"
        other = self.root / "Other"
        project.mkdir()
        other.mkdir()
        cwd = str(project)
        key = normalize_project_key(cwd)
        other_key = normalize_project_key(str(other))
        self.client.set_prefs({"mode": "manual"}, scope_cwd=str(other))
        patch = {
            "delegation_strategy": "balanced",
            "auto_effort_by_stage": {"plan": "low"},
            "auto_review_model": "",
            "block_high_cost_models": False,
            "orchestration_note": "",
        }
        self.client.set_prefs(patch, scope_cwd=cwd)
        effective = self.client.set_prefs({"auto_effort_by_stage": {"review": "xhigh"}}, scope_cwd=cwd)
        global_prefs = self.client.get_prefs()
        self.assertEqual(effective, self.client.get_prefs(cwd))
        self.assertEqual(effective["prefs_scope"], "project")
        self.assertEqual(effective["scope_cwd"], key)
        self.assertTrue(effective["has_project_override"])
        self.assertEqual(effective["project_overrides_keys"], sorted([key, other_key]))
        self.assertEqual(effective["delegation_strategy"], "balanced")
        self.assertEqual(effective["auto_primary_model"], "global-sol")
        self.assertEqual(effective["auto_review_model"], "")
        self.assertFalse(effective["block_high_cost_models"])
        self.assertEqual(effective["orchestration_note"], "")
        self.assertEqual(effective["auto_effort_by_stage"], {"plan": "low", "execute": "max", "review": "xhigh"})
        self.assertEqual(effective["reset_credit_policy"], global_prefs["reset_credit_policy"])
        self.assertTrue(effective["auto_check_update"])
        saved = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["project_overrides"], {
            key: {**patch, "auto_effort_by_stage": {"plan": "low", "review": "xhigh"}},
            other_key: {"mode": "manual"},
        })

        self.client.set_prefs({"auto_effort_by_stage": {"plan": "ultra", "execute": "high"}})
        self.assertEqual(self.client.get_prefs(cwd)["auto_effort_by_stage"], {
            "plan": "low", "execute": "high", "review": "xhigh",
        })
        reset = self.client.set_prefs({}, scope_cwd=cwd, reset_project_override=True)
        self.assertEqual(reset, self.client.get_prefs(cwd))
        self.assertFalse(reset["has_project_override"])
        self.assertEqual(reset["scope_cwd"], key)
        self.assertEqual(reset["project_overrides_keys"], [other_key])
        global_prefs = self.client.get_prefs()
        for field in PROJECT_PREF_FIELDS:
            self.assertEqual(reset[field], global_prefs[field], field)
        self.assertEqual(self.client.get_prefs(str(other))["mode"], "manual")

    def test_project_rejects_account_fields_and_invalid_reset_requests(self) -> None:
        self.client.set_prefs({"mode": "manual"}, scope_cwd=str(self.root))
        original = self.prefs_path.read_bytes()
        for updates, controls in (
            ({"auto_check_update": False}, {"scope_cwd": str(self.root)}),
            ({"reset_credit_policy": {}}, {"scope_cwd": str(self.root)}),
            ({}, {"reset_project_override": True}),
            ({"mode": "auto"}, {"scope_cwd": str(self.root), "reset_project_override": True}),
            ({}, {"scope_cwd": str(self.root), "reset_project_override": 1}),
        ):
            with self.subTest(updates=updates, controls=controls):
                with self.assertRaises(ValueError):
                    self.client.set_prefs(updates, **controls)
                self.assertEqual(self.prefs_path.read_bytes(), original)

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
        self.client.set_prefs({"orchestration_note": "Repo instructions"}, scope_cwd=str(nested))
        self.assertEqual(self.client.get_prefs(str(repo))["orchestration_note"], "Repo instructions")
        subprocess.run(["git", "init", "-q", str(nested)], check=True, capture_output=True)
        self.assertNotEqual(normalize_project_key(str(nested)), key)
        self.assertFalse(self.client.get_prefs(str(nested))["has_project_override"])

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

    def test_concurrent_process_saves_keep_both_project_patches(self) -> None:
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
prefs.write_prefs(Path(sys.argv[1]), {"orchestration_note": sys.argv[3]}, scope_cwd=sys.argv[2])
"""

        def save(project: Path) -> None:
            subprocess.run(
                [sys.executable, "-c", script, str(self.prefs_path), str(project), project.name],
                cwd=Path(__file__).resolve().parents[1],
                check=True, capture_output=True, timeout=15,
            )

        projects = [self.root / name for name in ("ProjectOne", "ProjectTwo")]
        for project in projects:
            project.mkdir()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(save, projects))
        self.assertEqual(read_prefs(self.prefs_path)["project_overrides"], {
            normalize_project_key(str(project)): {"orchestration_note": project.name} for project in projects
        })

    def test_list_models_exposes_current_preferences(self) -> None:
        self.rpc.side_effect = None
        self.rpc.return_value = {"data": [{"id": "gpt-6.2-sol"}]}
        for note in ("First", "Updated"):
            self.client.set_prefs({"orchestration_note": note})
            self.assertEqual(self.client.list_models()["user_prefs"], self.client.get_prefs())
            self.assertEqual(self.client.list_models()["user_prefs"]["orchestration_note"], note)
        self.client.set_prefs({"orchestration_note": "Project note"}, scope_cwd=str(self.root))
        self.assertEqual(self.client.list_models(cwd=str(self.root))["user_prefs"], self.client.get_prefs(str(self.root)))
        self.assertEqual(self.client.list_models()["user_prefs"]["orchestration_note"], "Updated")
        self.rpc.assert_called_with("model/list", {}, timeout_sec=15.0)


class TestPreferenceResolution(ClientTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(self.client, "_execute_turn", side_effect=self._fake_turn))
        self.cwd = str(self.root)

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
            "auto_primary_model": "project-sol",
            "auto_review_model": "user-astra",
            "auto_effort_by_stage": {"plan": "xhigh", "execute": "max", "review": "low"},
        }, scope_cwd=self.cwd)
        cases = [
            ("ask", self.client.ask, {"prompt": "Check"}, "project-sol", "xhigh"),
            ("run_task", self.client.run_task, {"prompt": "Check"}, "project-sol", "max"),
            ("start_task", self._start_task, {"prompt": "Check"}, "project-sol", "max"),
            ("review", self.client.review, {"acceptance_criteria": "Check"}, "user-astra", "low"),
            (
                "scoped review", self.client.review,
                {"acceptance_criteria": "Check", "paths": ["src/"]}, "user-astra", "low",
            ),
            (
                "review with empty paths", self.client.review,
                {"acceptance_criteria": "Check", "paths": []}, "user-astra", "low",
            ),
            ("generate_image", self.client.generate_image, {"prompt": "Check"}, "project-sol", None),
        ]
        for tier in ("simple", "medium", "complex"):
            cases.extend([
                (f"run_task {tier}", self.client.run_task, {"prompt": "Check", "task_tier": tier}, "project-sol", "max"),
                (f"start_task {tier}", self._start_task, {"prompt": "Check", "task_tier": tier}, "project-sol", "max"),
            ])
        for name, invoke, arguments, default_model, default_effort in cases:
            with self.subTest(name=name):
                result = invoke(cwd=self.cwd, **arguments)
                self.assertEqual(result["model"], default_model)
                self.assertEqual(result["reasoning_effort"], default_effort)
                result = invoke(cwd=self.cwd, model="other-sol", reasoning_effort="ultra", **arguments)
                self.assertEqual(result["model"], "other-sol")
                self.assertEqual(result["reasoning_effort"], "ultra")

    def test_project_manual_mode_has_one_model_and_effort_for_all_stages(self) -> None:
        self.client.set_prefs({
            "mode": "manual", "manual_model": "fixed-astra", "manual_reasoning_effort": "xhigh",
        }, scope_cwd=self.cwd)
        for invoke, args in (
            (self.client.ask, {"prompt": "Plan"}),
            (self.client.run_task, {"prompt": "Execute"}),
            (self._start_task, {"prompt": "Execute background"}),
            (self.client.review, {"acceptance_criteria": "Review"}),
        ):
            with self.subTest(invoke=invoke):
                result = invoke(cwd=self.cwd, model="try-override", reasoning_effort="low", **args)
                self.assertEqual((result["model"], result["reasoning_effort"]), ("fixed-astra", "xhigh"))

    def test_ask_uses_thread_cwd_and_rejects_a_conflicting_cwd(self) -> None:
        self.client.set_prefs({
            "auto_primary_model": "thread-sol", "auto_effort_by_stage": {"plan": "ultra"},
        }, scope_cwd=self.cwd)
        # An isolated new thread still uses global preferences when cwd is omitted.
        with mock.patch.object(self.client, "_get_ask_cwd", return_value=self.cwd):
            new = self.client.ask(prompt="New")
        self.assertEqual((new["model"], new["reasoning_effort"]), ("gpt-6.2-sol", "medium"))

        self.rpc.side_effect = None
        self.rpc.return_value = {"thread": {"id": "saved", "cwd": self.cwd}, "sandbox": {"type": "readOnly"}}
        resumed = self.client.ask(prompt="Resume", thread_id="saved")
        self.assertEqual((resumed["cwd"], resumed["model"], resumed["reasoning_effort"]), (
            self.cwd, "thread-sol", "ultra",
        ))
        self.rpc.assert_called_once_with("thread/resume", {"threadId": "saved"}, timeout_sec=15.0)
        self.assertEqual(self.client.ask(prompt="Continue", thread_id="saved", cwd=self.cwd), resumed)
        self.assertEqual(self.client.ask(prompt="Continue", thread_id="saved"), resumed)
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

    def test_start_task_resolves_preferences_once_at_submission(self) -> None:
        initial_patch = {"auto_primary_model": "submit-sol", "auto_effort_by_stage": {"execute": "xhigh"}}
        self.client.set_prefs(initial_patch, scope_cwd=self.cwd)
        with (
            mock.patch("codex_mcp.client.threading", wraps=threading) as client_threading,
            mock.patch.object(self.client, "get_prefs", wraps=self.client.get_prefs) as get_prefs,
        ):
            job = self.client.start_task(prompt="Execute", cwd=self.cwd, task_tier="simple", sandbox="read-only")
            self.client.set_prefs({
                "auto_primary_model": "later-sol", "auto_effort_by_stage": {"execute": "low"},
            }, scope_cwd=self.cwd)
            client_threading.Thread.call_args.kwargs["target"]()
        get_prefs.assert_called_once_with(cwd=self.cwd)
        result = self.client.task_status(job["job_id"])["result"]
        for payload in (job, result):
            self.assertEqual((payload["model"], payload["reasoning_effort"]), ("submit-sol", "xhigh"))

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
        self.client.set_prefs({"auto_review_model": ""}, scope_cwd=self.cwd)
        self.assertEqual(self.client.review(cwd=self.cwd, acceptance_criteria="Check")["model"], "primary-astra")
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
