import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import tomllib
import unittest
from unittest import mock

from codex_mcp.__version__ import __version__
from codex_mcp.client import CodexAppServerClient
import codex_mcp.git_audit as git_audit
from codex_mcp.git_audit import capture_git_baseline, compute_git_delta, get_git_status_map
from codex_mcp.routing import (
    audit_track_compliance, decide_route, get_routing_policy, validate_and_build_blind_plan_prompt, validate_direct_scope,
)
from codex_mcp.telemetry import TelemetryStore
from codex_mcp.tool_registry import resolve_public_tool_name
import run_server


class TestBlindPlanValidation(unittest.TestCase):
    def test_rejects_anchoring_in_verbatim_input_and_constraints(self):
        meta_phrases = (
            "Plan A", "方案 A", "方案草稿", "my plan", "I propose", "I drafted", "I recommend",
            "we recommend", "we decided", "preferred approach", "Do you agree", "confirm whether",
            "我建议采用", "推荐方案", "请按以下方案", "基于我的方案", "方案B",
        )
        constraint_only_steering = (
            "方案 二", "方案3", "新增字段", "重构为", "改为使用", "采用 Redis 实现",
            "第一步", "STEP 1", "implement via Redis", "use SQLite instead of Redis", "add field",
            "create module", "architecture should be",
        )
        for phrase in meta_phrases:
            with self.subTest(phrase=phrase):
                with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
                    validate_and_build_blind_plan_prompt(user_request=f"Assess this. {phrase} a cache.")
                with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
                    validate_and_build_blind_plan_prompt(user_request="Design a cache.", constraints=[phrase])
        for phrase in constraint_only_steering:
            with self.subTest(steering=phrase):
                # Allowed in genuine verbatim user_request (v2 fix), still rejected in orchestrator constraints.
                prompt, source = validate_and_build_blind_plan_prompt(user_request=f"Task: {phrase} for cache.")
                self.assertEqual(source, "verbatim_input")
                self.assertIn(phrase, prompt)
                with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
                    validate_and_build_blind_plan_prompt(user_request="Design a cache.", constraints=[phrase])
        for constraint in ("RAM < 512 MB\nLatency < 5ms", "RAM < 512 MB\rLatency < 5ms", "RAM < 512 MB\u2028Latency < 5ms"):
            with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
                validate_and_build_blind_plan_prompt(user_request="Design a cache.", constraints=[constraint])
        prompt, source = validate_and_build_blind_plan_prompt(
            user_request="Build a job queue. Use PostgreSQL for persistence.",
        )
        self.assertEqual(source, "verbatim_input")
        self.assertIn("Use PostgreSQL for persistence.", prompt)
        with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
            validate_and_build_blind_plan_prompt(
                user_request="Design a cache.",
                constraints=["Use Redis as the shared cache."],
            )

    def test_context_paths_are_relative_and_cannot_carry_prose(self):
        with TemporaryDirectory() as cwd:
            (Path(cwd) / "project files").mkdir()
            paths = ["pkg\\cache.py", "project files", "README.md"]
            prompt, source = validate_and_build_blind_plan_prompt(
                cwd=cwd, user_request="Design a cache.", context_paths=paths, constraints=["RAM < 512 MB"],
            )
            self.assertEqual(source, "verbatim_input")
            self.assertEqual(json.loads(prompt.split("\n\n", 1)[1]), {
                "user_request": "Design a cache.",
                "context_paths": ["pkg/cache.py", "project files", "README.md"],
                "constraints": ["RAM < 512 MB"],
            })
            for path in ("../outside", "C:outside", "/tmp/file", "src/file\n", "Inspect the old backend.", "x" * 261):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "^BLIND_PLAN_VIOLATION:"):
                    validate_and_build_blind_plan_prompt(cwd=cwd, user_request="Design a cache.", context_paths=[path])

    def test_uses_latest_nonempty_transcript_user_turn_and_still_checks_constraints(self):
        key = "chat-123"
        with TemporaryDirectory() as cwd, mock.patch.dict(os.environ, {
            "AGY_APP_DATA_DIR": cwd, "ANTIGRAVITY_CONVERSATION_ID": key,
        }):
            transcript = Path(cwd) / "brain" / key / ".system_generated" / "logs" / "transcript.jsonl"
            transcript.parent.mkdir(parents=True)
            turns = [
                {"role": "user", "content": "Earlier request."},
                {"message": {"role": "user", "content": [{"type": "text", "text": "Design a cache."}]}},
                {"role": "assistant", "content": "I propose a cache."},
                {"role": "user", "content": " "},
            ]
            transcript.write_text("\n".join(map(json.dumps, turns)) + "\n{incomplete", encoding="utf-8")
            prompt, source = validate_and_build_blind_plan_prompt(session_key=key)
            self.assertEqual(source, "host_transcript")
            self.assertIn("Design a cache.", prompt)
            self.assertNotIn("I propose a cache.", prompt)
            prompt, source = validate_and_build_blind_plan_prompt(session_key=key, user_request="Design a queue.")
            self.assertEqual(source, "verbatim_input")
            self.assertIn("Design a queue.", prompt)
            with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
                validate_and_build_blind_plan_prompt(session_key=key, constraints=["Do you agree?"])
            transcript.write_text(json.dumps({"role": "user", "content": "Compare Plan A designs."}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
                validate_and_build_blind_plan_prompt(session_key=key)
            with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_VIOLATION:"):
                validate_and_build_blind_plan_prompt(session_key="../chat-123")

    def test_transcript_fallback_never_opens_an_unbound_conversations_transcript(self):
        with TemporaryDirectory() as cwd:
            wrong_key = "different-chat"
            transcript = Path(cwd) / "brain" / wrong_key / ".system_generated" / "logs" / "transcript.jsonl"
            transcript.parent.mkdir(parents=True)
            transcript.write_text(json.dumps({"role": "user", "content": "Private design request."}), encoding="utf-8")
            for binding in ({}, {"ANTIGRAVITY_CONVERSATION_ID": "active-chat"}, {"AGY_CONVERSATION_ID": "active-chat"}):
                with (
                    self.subTest(binding=binding),
                    mock.patch.dict(os.environ, {"AGY_APP_DATA_DIR": cwd, **binding}, clear=True),
                    mock.patch.object(Path, "open") as open_path,
                ):
                    with self.assertRaisesRegex(ValueError, "requires explicit verbatim user_request"):
                        validate_and_build_blind_plan_prompt(session_key=wrong_key)
                    open_path.assert_not_called()
            with mock.patch.dict(os.environ, {"AGY_APP_DATA_DIR": cwd, "AGY_CONVERSATION_ID": wrong_key}, clear=True):
                self.assertEqual(validate_and_build_blind_plan_prompt(session_key=wrong_key)[1], "host_transcript")


class TestRoutingPolicy(unittest.TestCase):
    def test_policy_structure_and_independent_copies(self):
        policy = get_routing_policy()
        self.assertEqual(policy["policy_version"], "v3")
        self.assertEqual(policy["schema_version"], 4)
        self.assertEqual(policy["simple_owner"], "antigravity")
        self.assertEqual(
            policy["collaboration_patterns"],
            ["solo_fast", "spec_split_parallel", "adversarial_codesign", "producer_critic", "wave_dag"],
        )
        self.assertEqual(policy["collaboration_intensities"], ["light", "standard", "strict"])
        self.assertEqual(policy["agy_model_policy"], "hybrid_hint_and_subagent")
        self.assertEqual(policy["autonomy_levels"], ["autopilot", "checkpoint", "copilot"])
        self.assertEqual(policy["simple_gate"]["max_files"], 2)
        self.assertEqual(policy["simple_gate"]["max_changed_lines"], 80)
        self.assertEqual(policy["wave_dag"]["max_subtasks"], 6)
        snapshot = json.dumps(policy, sort_keys=True)
        policy["simple_gate"]["max_files"] = 99
        policy["collaboration_patterns"].clear()
        self.assertEqual(json.dumps(get_routing_policy(), sort_keys=True), snapshot)

    def test_direct_scope(self):
        with TemporaryDirectory() as cwd:
            (Path(cwd) / "folder").mkdir()
            for paths in (None, [], ["one.py"], ["one.py", "folder/two.py"], ["one.py", "./one.py", "two.py"]):
                with self.subTest(paths=paths):
                    validate_direct_scope(cwd, paths)
            for paths in (
                ["one.py", "two.py", "three.py"], ["*.py"], ["f?.py"], ["[ab].py"],
                ["folder"], ["new/"], ["new\\"], [" "], ["./"], [str(Path(cwd) / "folder")],
                ["../escape"], ["nested/../escape"], [r"..\escape"], [str(Path(cwd) / "new-file")],
                ["C:escape"], [r"C:\escape"], [r"\server\share\escape"],
            ):
                with self.subTest(paths=paths), self.assertRaisesRegex(ValueError, "^TRACK_ESCALATION_REQUIRED:"):
                    validate_direct_scope(cwd, paths)
            paths = ["folder/A.py", "folder\\a.py", "two.py"]
            if os.name == "nt":
                validate_direct_scope(cwd, paths)
            else:
                with self.assertRaisesRegex(ValueError, "^TRACK_ESCALATION_REQUIRED:"):
                    validate_direct_scope(cwd, paths)

    def test_direct_scope_rejects_resolved_escape(self):
        with TemporaryDirectory() as cwd, TemporaryDirectory() as outside:
            try:
                (Path(cwd) / "redirect").symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                # Verify resolution handling even without Windows symlink privileges.
                resolve = Path.resolve

                def resolve_redirect(path, *args, **kwargs):
                    if path.name == "escape":
                        return Path(outside) / "escape"
                    return resolve(path, *args, **kwargs)

                with mock.patch.object(type(Path(cwd)), "resolve", resolve_redirect):
                    with self.assertRaisesRegex(ValueError, "^TRACK_ESCALATION_REQUIRED:"):
                        validate_direct_scope(cwd, ["redirect/escape"])
            else:
                with self.assertRaisesRegex(ValueError, "^TRACK_ESCALATION_REQUIRED:"):
                    validate_direct_scope(cwd, ["redirect/escape"])

    def test_track_audit(self):
        base = {"is_git_repo": True, "total_changed_files": 2, "total_changed_lines": 80}
        self.assertEqual(audit_track_compliance("direct", base), {
            "policy_version": "v3", "declared_track": "direct", "effective_track": "direct",
            "status": "ok", "exceeded": False, "requires_review": False,
            "changed_files_count": 2, "changed_lines_count": 80, "reason_codes": [],
        })
        for update, reason in (
            ({"total_changed_files": 3}, "EXCEEDED_MAX_FILES"),
            ({"total_changed_lines": 81}, "EXCEEDED_MAX_LINES"),
            ({"has_deleted_or_renamed": True}, "DELETED_OR_RENAMED_FILES"),
            ({"scope_violations": [{"path": "one.py"}]}, "SCOPE_VIOLATION"),
            ({"out_of_scope_changes": [{"path": "two.py"}]}, "OUT_OF_SCOPE_CHANGES"),
        ):
            with self.subTest(reason=reason):
                result = audit_track_compliance("direct", {**base, **update})
                self.assertEqual(result["reason_codes"], [reason])
                self.assertEqual(result["status"], "escalated")
                self.assertEqual(result["effective_track"], "escalated")
                self.assertTrue(result["exceeded"])
                self.assertTrue(result["requires_review"])
        self.assertFalse(audit_track_compliance("direct", {**base, "is_git_repo": False,
                                                           "total_changed_lines": 81})["requires_review"])
        for track in ("dual_plan", "wave"):
            for files in (0, 1):
                result = audit_track_compliance(track, {**base, "total_changed_files": files,
                                                        "has_deleted_or_renamed": True})
                self.assertEqual(result["effective_track"], track)
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["reason_codes"], [])
                self.assertFalse(result["exceeded"])
                self.assertIs(result["requires_review"], bool(files))
        wave_violation = audit_track_compliance("wave", {**base, "scope_violations": [{"path": "bad.py"}]})
        self.assertEqual(wave_violation["reason_codes"], ["SCOPE_VIOLATION"])
        self.assertTrue(wave_violation["exceeded"])


class TestDecideRoute(unittest.TestCase):
    def test_low_risk_keeps_profile_efforts_without_elasticity(self):
        result = decide_route(
            task_summary="Implement backend helper", profile_hint="software_engineering",
            risk_level="low", collaboration_intensity="strict", estimated_files=4,
            quota_elasticity={"enabled": False}, codex_5h_remaining=10,
            auto_effort_by_stage={"plan": "low", "execute": "medium", "review": "low"},
        )
        self.assertEqual(result["risk_level"], "low")
        budget = result["effort_budget"]
        self.assertEqual(budget["quota_zone"], "red")
        self.assertEqual(budget["efforts"], {"plan": "high", "execute": "high", "review": "xhigh"})
        plan = result["three_stage_plan"]
        self.assertEqual([plan[s]["codex_effort"] for s in ("design", "develop", "verify")],
                         ["high", "high", "xhigh"])

    def test_manual_effort_drives_plan_and_next_steps(self):
        result = decide_route(
            task_summary="Implement backend helper", profile_hint="software_engineering",
            collaboration_intensity="strict", estimated_files=4, mode="manual", manual_effort="max",
        )
        plan = result["three_stage_plan"]
        for stage in ("design", "develop", "verify"):
            self.assertEqual(plan[stage]["codex_effort"], "max")
        steps = "\n".join(result["next_steps"])
        self.assertEqual(steps.count("reasoning_effort='max'"), 2)
        self.assertIn(f"[{plan['develop']['codex_model']}/max]", steps)

    def test_codex_disabled_always_routes_local_solo_fast(self):
        res = decide_route(
            task_summary="Refactor auth and billing",
            codex_enabled=False,
            estimated_files=20,
            estimated_lines=1000,
            subtask_count=4,
            risk_level="high",
            risk_signals=["auth_security"],
        )
        self.assertEqual(res["policy_version"], "v3")
        self.assertEqual(res["collaboration_pattern"], "solo_fast")
        self.assertEqual(res["owner"], "antigravity")
        self.assertFalse(res["require_codex"])
        self.assertEqual(res["reason"], "codex_disabled_local")

    def test_simple_inclusive_limits_and_explicit_direct(self):
        local = decide_route(task_summary="Small helper tweak", estimated_files=2, estimated_lines=80)
        self.assertEqual(local["collaboration_pattern"], "solo_fast")
        self.assertEqual(local["owner"], "antigravity")
        self.assertFalse(local["require_codex"])

        direct = decide_route(
            task_summary="Small helper tweak", estimated_files=2, estimated_lines=80, explicit_codex_direct=True,
        )
        self.assertEqual(direct["collaboration_pattern"], "solo_fast")
        self.assertEqual(direct["owner"], "codex")
        self.assertEqual(direct["execution_track"], "direct")
        self.assertTrue(direct["require_codex"])

    def test_complex_triggers_and_biases(self):
        wave = decide_route(
            task_summary="Build API and worker modules", subtask_count=3, estimated_files=5, estimated_lines=220,
        )
        self.assertEqual(wave["collaboration_pattern"], "wave_dag")
        self.assertEqual(wave["execution_track"], "wave")
        self.assertTrue(wave["require_contract_lock"])
        develop = next(step for step in wave["next_steps"] if step.startswith("Stage 2"))
        self.assertIn(f"reasoning_effort='{wave['effort_budget']['efforts']['execute']}'", develop)

        codesign = decide_route(
            task_summary="Migrate persistence schema",
            estimated_files=1,
            estimated_lines=10,
            risk_signals=["schema_migration"],
        )
        self.assertEqual(codesign["collaboration_pattern"], "adversarial_codesign")
        self.assertEqual(codesign["risk_level"], "high")
        self.assertTrue(codesign["require_blind_plan"])
        self.assertTrue(codesign["enable_cross_exam"])

        light_route = decide_route(
            task_summary="Implement feature",
            collaboration_intensity="light",
            estimated_files=4,
            estimated_lines=180,
        )
        self.assertEqual(light_route["collaboration_intensity"], "light")
        self.assertFalse(light_route["review_strategy"]["required"])
        self.assertFalse(light_route["two_stage_plan"]["dual_track_review"])

        strict_route = decide_route(
            task_summary="Implement feature",
            collaboration_intensity="strict",
            estimated_files=3,
            estimated_lines=120,
        )
        self.assertEqual(strict_route["collaboration_intensity"], "strict")
        self.assertTrue(strict_route["two_stage_plan"]["design_audit_required"])
        self.assertTrue(strict_route["review_strategy"]["required"])
        self.assertTrue(strict_route["two_stage_plan"]["dual_track_review"])

    def test_invalid_inputs_rejected(self):
        for name, values in (
            ("codex_enabled", ("true", 1, None)),
            ("collaboration_intensity", ("balanced", "codex_first", "capability_native", "other", None)),
            ("autonomy_level", ("manual", None)),
            ("risk_level", ("critical", None)),
            ("explicit_pattern", ("dual_plan", "invalid")),
            ("estimated_files", (-1, True, 1.5, "1")),
            ("estimated_lines", (-1, False, "2")),
            ("subtask_count", (-1, True, "2")),
            ("explicit_codex_direct", ("true", 1, None)),
        ):
            for value in values:
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    decide_route(**{name: value})


class TestGitTrackMetrics(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(
            ["git", "-C", str(self.root), "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            check=True, capture_output=True,
        )

    def test_counts_all_changes_before_scope_filtering(self):
        (self.root / "tracked.txt").write_bytes(b"old\nkeep\n")
        (self.root / "deleted.txt").write_bytes(b"one\ntwo\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        before = get_git_status_map(str(self.root))
        (self.root / "tracked.txt").write_bytes(b"staged\nkeep\n")
        self.git("add", "tracked.txt")
        (self.root / "tracked.txt").write_bytes(b"final\nkeep\nextra\n")
        (self.root / "deleted.txt").unlink()
        (self.root / "new.txt").write_bytes(b"line\r\nlast")
        (self.root / "binary.dat").write_bytes(b"binary\0\n")
        delta = compute_git_delta(str(self.root), before, allowed_paths=["tracked.txt"])
        self.assertEqual([item["path"] for item in delta["changed_files"]], ["tracked.txt"])
        self.assertEqual(len(delta["out_of_scope_changes"]), 3)
        self.assertEqual(delta["total_changed_files"], 4)
        self.assertEqual(delta["total_changed_lines"], 7)
        self.assertTrue(delta["has_deleted_or_renamed"])

    def test_counts_staged_unstaged_and_untracked_without_head(self):
        before = get_git_status_map(str(self.root))
        (self.root / "staged.txt").write_bytes(b"one\n")
        self.git("add", "staged.txt")
        (self.root / "staged.txt").write_bytes(b"one\ntwo\n")
        (self.root / "new.txt").write_bytes(b"three")
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_files"], 2)
        self.assertEqual(delta["total_changed_lines"], 3)
        self.assertFalse(delta["has_deleted_or_renamed"])

    def test_marks_rename_and_preserves_its_net_line_count(self):
        (self.root / "old.txt").write_bytes(b"original\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        before = get_git_status_map(str(self.root))
        self.git("mv", "old.txt", "new.txt")
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_files"], 1)
        self.assertEqual(delta["total_changed_lines"], 0)
        self.assertTrue(delta["has_deleted_or_renamed"])
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], ["DELETED_OR_RENAMED_FILES"])

    def test_preserves_legacy_status_and_checks_directories_at_git_root(self):
        (self.root / "folder").mkdir()
        (self.root / "nested").mkdir()
        (self.root / "file.txt").write_bytes(b"one\n")
        before = get_git_status_map(str(self.root))
        self.git("add", "file.txt")
        self.git("commit", "-qm", "base")
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["changed_files"], [{"path": "file.txt", "status": "reverted_or_committed"}])
        self.assertFalse(delta["has_deleted_or_renamed"])
        with self.assertRaisesRegex(ValueError, "^TRACK_ESCALATION_REQUIRED:"):
            validate_direct_scope(str(self.root / "nested"), ["folder"])


    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "snapshot")

    def test_baseline_excludes_existing_dirty_lines(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"base\n")
        self.commit()
        tracked.write_bytes(b"base\n" + b"existing edit\n" * 100)
        before = capture_git_baseline(str(self.root))
        with tracked.open("ab") as stream:
            stream.write(b"task edit\n")
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_lines"], 1)
        self.assertTrue(delta["audit_complete"])
        self.assertFalse(audit_track_compliance("direct", delta)["exceeded"])

    def test_staging_and_committing_existing_dirty_content_counts_only_new_lines(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"base\n")
        self.commit()
        tracked.write_bytes(b"base\n" + b"existing edit\n" * 100)
        before = capture_git_baseline(str(self.root))
        with tracked.open("ab") as stream:
            stream.write(b"task edit\n")
        self.git("add", "tracked.txt")
        staged = compute_git_delta(str(self.root), before)
        self.assertTrue(staged["audit_complete"])
        self.assertEqual(staged["total_changed_lines"], 1)
        self.commit()
        committed = compute_git_delta(str(self.root), before)
        self.assertTrue(committed["audit_complete"])
        self.assertEqual(committed["total_changed_lines"], 1)

    def test_baseline_captures_stage_only_changes_with_worktree_at_head(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"base\n")
        self.commit()
        before = capture_git_baseline(str(self.root))
        tracked.write_bytes(b"base\n" + b"staged\n" * 85)
        self.git("add", "tracked.txt")
        tracked.write_bytes(b"base\n")
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_lines"], 85)
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], ["EXCEEDED_MAX_LINES"])

    def test_identical_lines_added_at_distinct_staged_and_worktree_positions_count_separately(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"anchor\n")
        self.commit()
        before = capture_git_baseline(str(self.root))
        tracked.write_bytes(b"duplicate\n" * 41 + b"anchor\n")
        self.git("add", "tracked.txt")
        tracked.write_bytes(b"anchor\n" + b"duplicate\n" * 41)
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_lines"], 82)
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], ["EXCEEDED_MAX_LINES"])

    def test_baseline_detects_index_change_when_status_and_disk_stay_the_same(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"head\n")
        self.commit()
        tracked.write_bytes(b"index old\n")
        self.git("add", "tracked.txt")
        tracked.write_bytes(b"head\n")
        before = capture_git_baseline(str(self.root))
        tracked.write_bytes(b"index new\n")
        self.git("add", "tracked.txt")
        tracked.write_bytes(b"head\n")
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_files"], 1)
        self.assertEqual(delta["total_changed_lines"], 2)

    def test_commit_counts_all_files_lines_and_later_edits_once_per_file(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"base\n")
        self.commit()
        before = capture_git_baseline(str(self.root))
        tracked.write_bytes(b"base\n" + b"committed\n" * 81)
        (self.root / "new-a.txt").write_bytes(b"a\n")
        (self.root / "new-b.txt").write_bytes(b"b\n")
        self.commit()
        with tracked.open("ab") as stream:
            stream.write(b"after commit\n")
        delta = compute_git_delta(str(self.root), before)
        self.assertTrue(delta["audit_complete"])
        self.assertEqual(delta["total_changed_files"], 3)
        self.assertEqual(delta["total_changed_lines"], 84)
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"],
                         ["EXCEEDED_MAX_FILES", "EXCEEDED_MAX_LINES"])

    def test_commit_captures_rename_and_delete(self):
        (self.root / "old.txt").write_bytes(b"rename me\n")
        (self.root / "removed.txt").write_bytes(b"delete me\n")
        self.commit()
        before = capture_git_baseline(str(self.root))
        self.git("mv", "old.txt", "new.txt")
        (self.root / "removed.txt").unlink()
        self.commit()
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_files"], 2)
        self.assertEqual(delta["total_changed_lines"], 1)
        self.assertTrue(delta["has_deleted_or_renamed"])
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], ["DELETED_OR_RENAMED_FILES"])

    def test_first_commit_is_captured_without_a_prior_head(self):
        before = capture_git_baseline(str(self.root))
        (self.root / "new.txt").write_bytes(b"committed\n")
        self.commit()
        delta = compute_git_delta(str(self.root), before)
        self.assertTrue(delta["audit_complete"])
        self.assertEqual(delta["total_changed_files"], 1)
        self.assertEqual(delta["total_changed_lines"], 1)

    def test_revert_counts_lines_without_flagging_deletion(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"base\n")
        self.commit()
        tracked.write_bytes(b"base\ndirty\n")
        before = capture_git_baseline(str(self.root))
        self.git("checkout", "--", "tracked.txt")
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_lines"], 1)
        self.assertTrue(tracked.exists())
        self.assertFalse(delta["has_deleted_or_renamed"])
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], [])

    def test_audit_fails_closed_on_status_or_required_diff_failure(self):
        (self.root / "tracked.txt").write_bytes(b"base\n")
        self.commit()
        before = capture_git_baseline(str(self.root))
        (self.root / "tracked.txt").write_bytes(b"updated\n")
        self.commit()

        for command in ("status", "--name-status", "--numstat"):
            def fail_selected(root, args, **kwargs):
                return None if command in args else real_git(root, args, **kwargs)

            real_git = git_audit._run_git
            with self.subTest(command=command), mock.patch.object(git_audit, "_run_git", side_effect=fail_selected):
                delta = compute_git_delta(str(self.root), before)
                self.assertTrue(delta["is_git_repo"])
                self.assertIs(delta["audit_complete"], False)
                audit = audit_track_compliance("direct", delta)
                self.assertEqual(audit["effective_track"], "escalated")
                self.assertTrue(audit["requires_review"])
                self.assertIn("AUDIT_UNAVAILABLE", audit["reason_codes"])

    def test_exact_match_preserves_leading_space_in_git_path(self):
        (self.root / "tracked.txt").write_bytes(b"base\n")
        self.commit()
        before = capture_git_baseline(str(self.root))
        (self.root / " tracked.txt").write_bytes(b"sneaky\n")
        delta = compute_git_delta(
            str(self.root), before, allowed_paths=["tracked.txt"], exact_allowed_files=True,
        )
        self.assertEqual(delta["changed_files"], [])
        self.assertEqual(delta["out_of_scope_changes"], [{"path": " tracked.txt", "status": "??"}])
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], ["OUT_OF_SCOPE_CHANGES"])

    def test_staged_additions_before_anchor_not_cancelled_by_unstaged_after_anchor(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"anchor\n")
        self.commit()
        # Pre-existing 100 unstaged lines AFTER anchor.
        extra = b"".join(f"dup-{i}\n".encode() for i in range(100))
        tracked.write_bytes(b"anchor\n" + extra)
        before = capture_git_baseline(str(self.root))
        # Stage 100 identical lines BEFORE anchor while restoring worktree to pre-task content.
        tracked.write_bytes(extra + b"anchor\n")
        self.git("add", "tracked.txt")
        tracked.write_bytes(b"anchor\n" + extra)
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_lines"], 100)
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], ["EXCEEDED_MAX_LINES"])

    def test_partial_commit_does_not_count_preexisting_unstaged_lines(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"top\nbottom\n")
        self.commit()
        pre_unstaged = b"".join(f"dirty-{i}\n".encode() for i in range(100))
        tracked.write_bytes(b"top\nbottom\n" + pre_unstaged)
        before = capture_git_baseline(str(self.root))
        # Task commits only 1 new line near top while leaving the 100 pre-existing unstaged lines in worktree.
        tracked.write_bytes(b"top\ntask-new\nbottom\n")
        self.git("add", "tracked.txt")
        self.commit()
        tracked.write_bytes(b"top\ntask-new\nbottom\n" + pre_unstaged)
        delta = compute_git_delta(str(self.root), before)
        self.assertEqual(delta["total_changed_lines"], 1)
        self.assertEqual(audit_track_compliance("direct", delta)["status"], "ok")

    def test_staged_deletion_followed_by_disk_unlink_marks_removal(self):
        tracked = self.root / "tracked.txt"
        tracked.write_bytes(b"base\n")
        self.commit()
        self.git("rm", "--cached", "-q", "tracked.txt")
        before = capture_git_baseline(str(self.root))
        tracked.unlink()
        delta = compute_git_delta(str(self.root), before)
        self.assertTrue(delta["has_deleted_or_renamed"])
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], ["DELETED_OR_RENAMED_FILES"])

    def test_git_root_probe_failure_fails_closed_on_direct(self):
        with mock.patch.object(git_audit, "_run_git", return_value=None):
            before = capture_git_baseline(str(self.root))
            self.assertIsNotNone(before)
            delta = compute_git_delta(str(self.root), before)
        self.assertTrue(delta["is_git_repo"])
        self.assertIs(delta["audit_complete"], False)
        self.assertEqual(audit_track_compliance("direct", delta)["reason_codes"], ["AUDIT_UNAVAILABLE"])


class TestExecutionTrack(unittest.TestCase):
    def setUp(self):
        self.cwd = self.enterContext(TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(Path(self.cwd) / "calls.jsonl"),
            "CODEX_QUOTA_DECISIONS_DB": str(Path(self.cwd) / "decisions.db"),
        }))
        self.client = CodexAppServerClient()
        self.client.set_prefs({"codex_enabled": True})
        self.addCleanup(self.client.shutdown)

    def test_v3_preferences_and_policy_surfaces(self):
        key = "chat:test"
        effective_prefs = self.client.set_prefs({"codex_enabled": False}, session_key=key)
        self.assertEqual(effective_prefs, self.client.get_prefs(key))
        self.assertNotIn("routing_policy", effective_prefs)
        saved = json.loads(self.client._prefs_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["schema_version"], 4)
        self.assertNotIn("routing_policy", json.dumps(saved))
        policy = get_routing_policy()
        self.assertEqual(self.client.list_models(key)["routing_policy"], policy)
        self.assertEqual(run_server._call_tool(self.client, "agy-codex-app-get-prefs", {"session_key": key}),
                         {**effective_prefs, "routing_policy": policy})
        self.assertEqual(run_server._call_tool(self.client, "agy-codex-open-status", {"session_key": key})["prefs"],
                         {**effective_prefs, "routing_policy": policy})

    def test_set_prefs_transport_includes_policy_and_runtime_version(self):
        result = run_server._call_tool(self.client, "agy-codex-app-set-prefs", {"mode": "manual"})
        self.assertEqual(result, {**self.client.get_prefs(), "routing_policy": get_routing_policy()})
        with (run_server.REPO_ROOT / "pyproject.toml").open("rb") as metadata:
            project_version = tomllib.load(metadata)["project"]["version"]
        self.assertEqual(__version__, project_version)
        self.assertEqual(run_server.__version__, project_version)

    def test_read_only_direct_still_preflights_both_entry_points(self):
        (Path(self.cwd) / "folder").mkdir()
        for tool in ("codex-run-task", "codex-start-task"):
            for paths in (["folder"], ["*.py"], ["  "], ["a", "b", "c"]):
                with self.subTest(tool=tool, paths=paths):
                    with self.assertRaisesRegex(ValueError, "^TRACK_ESCALATION_REQUIRED:"):
                        run_server._call_tool(self.client, tool, {
                            "prompt": "test", "cwd": self.cwd, "sandbox": "read-only",
                            "execution_track": "direct", "allowed_paths": paths,
                        })
        self.assertFalse(self.client.telemetry.path.exists())

    def test_exact_direct_scope_and_failed_turn_telemetry(self):
        root = Path(self.cwd) / "repo"
        root.mkdir()
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)

        def execute(**kwargs):
            folder = root / "allowed.txt"
            folder.mkdir()
            (folder / "child.txt").write_bytes(b"edit\n")
            return {"text": "done"}

        def fail(**kwargs):
            (root / "allowed.txt" / "child.txt").write_bytes(b"edit\n" + b"partial\n" * 81)
            raise RuntimeError("turn failed after writing")

        args = {"prompt": "test", "cwd": str(root), "execution_track": "direct", "allowed_paths": ["allowed.txt"]}
        with (
            mock.patch.object(self.client, "_resolve_execution_options", return_value=("model", None)),
            mock.patch.object(self.client, "_build_quota_warning", return_value=None),
            mock.patch.object(self.client, "_execute_turn", side_effect=execute),
        ):
            result = self.client.run_task(**args)
        self.assertEqual(result["changed_files"], [])
        self.assertEqual(result["out_of_scope_changes"], [{"path": "allowed.txt/child.txt", "status": "??"}])
        self.assertEqual(result["track_audit"]["reason_codes"], ["OUT_OF_SCOPE_CHANGES"])
        self.assertEqual(result["track_audit"]["effective_track"], "escalated")

        git = ["git", "-C", str(root)]
        subprocess.run([*git, "add", "."], check=True, capture_output=True)
        subprocess.run(
            [*git, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "snapshot"],
            check=True, capture_output=True,
        )
        args["allowed_paths"] = ["allowed.txt/child.txt"]
        with (
            mock.patch.object(self.client, "_resolve_execution_options", return_value=("model", None)),
            mock.patch.object(self.client, "_execute_turn", side_effect=fail),
            self.assertRaisesRegex(RuntimeError, "turn failed after writing"),
        ):
            self.client.run_task(**args)
        record = json.loads(self.client.telemetry.path.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["error"], "turn failed after writing")
        self.assertEqual(record["execution_track"], "escalated")
        self.assertEqual(record["track_reasons"], ["EXCEEDED_MAX_LINES"])
        self.assertEqual(record["changed_files"], [{"path": "allowed.txt/child.txt", "status": "M"}])
        self.assertIn("allowed.txt/child.txt", record["diff_stat"])

        with (
            mock.patch.object(self.client, "_resolve_execution_options", return_value=("model", None)),
            mock.patch.object(self.client, "_execute_turn", side_effect=RuntimeError("original turn error")),
            mock.patch("codex_mcp.client.compute_git_delta", side_effect=RuntimeError("audit error")),
            self.assertRaisesRegex(RuntimeError, "^original turn error$"),
        ):
            self.client.run_task(**args)
        record = json.loads(self.client.telemetry.path.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(record["track_reasons"], ["AUDIT_UNAVAILABLE"])

        # Read-only direct task failure with baseline still runs best-effort audit.
        with (
            mock.patch.object(self.client, "_resolve_execution_options", return_value=("model", None)),
            mock.patch.object(self.client, "_execute_turn", side_effect=RuntimeError("ro turn failed")),
            mock.patch("codex_mcp.client.compute_git_delta", side_effect=RuntimeError("ro audit failed")),
            self.assertRaisesRegex(RuntimeError, "^ro turn failed$"),
        ):
            self.client.run_task(**{**args, "sandbox": "read-only"})
        record = json.loads(self.client.telemetry.path.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["execution_track"], "escalated")
        self.assertEqual(record["track_reasons"], ["AUDIT_UNAVAILABLE"])

    def test_task_tool_schemas_declare_optional_execution_track(self):
        for tool in run_server.TOOLS:
            if tool["name"] in {"codex-run-task", "codex-start-task"}:
                schema = tool["inputSchema"]
                self.assertNotIn("execution_track", schema["required"])
                self.assertEqual(schema["properties"]["execution_track"], {
                    "type": "string", "enum": ["direct", "dual_plan", "wave"],
                })

    def test_preflight_rejects_both_entry_points_before_execution(self):
        with mock.patch.object(self.client, "_execute_turn") as turn:
            for name in ("codex-run-task", "codex-start-task"):
                args = {"prompt": "test", "cwd": self.cwd, "allowed_paths": ["a", "b", "c"]}
                with self.subTest(name=name):
                    with self.assertRaisesRegex(ValueError, "^TRACK_ESCALATION_REQUIRED:"):
                        run_server._call_tool(self.client, name, {**args, "execution_track": "direct"})
                    with self.assertRaisesRegex(ValueError, "^TRACK_ESCALATION_REQUIRED:"):
                        run_server._call_tool(self.client, name, {**args, "execution_track": "direct",
                                                                "allowed_paths": [" "]})
                    with self.assertRaisesRegex(ValueError, "execution_track"):
                        run_server._call_tool(self.client, name, {**args, "execution_track": "other"})
            turn.assert_not_called()
        self.assertEqual(self.client._jobs, {})
        self.assertFalse(self.client.telemetry.path.exists())

    def test_sync_and_async_audit_and_persist_effective_track(self):
        delta = {"is_git_repo": True, "total_changed_files": 1, "total_changed_lines": 81}

        def execute(**kwargs):
            active = self.client.telemetry.get_snapshot()["active_calls"]
            self.assertEqual(active[0]["execution_track"], expected_track)
            return {"text": "completed", "cwd": self.cwd}

        cases = [
            ("codex-run-task", "direct", "escalated", ["EXCEEDED_MAX_LINES"], True),
            ("codex-start-task", "direct", "escalated", ["EXCEEDED_MAX_LINES"], True),
            ("codex-start-task", "dual_plan", "dual_plan", [], True),
            ("codex-run-task", None, None, [], False),
        ]
        with (
            mock.patch.object(self.client, "_resolve_execution_options", return_value=("model", None)),
            mock.patch.object(self.client, "_execute_turn", side_effect=execute),
            mock.patch.object(self.client, "_build_quota_warning", return_value=None),
            mock.patch("codex_mcp.client.compute_git_delta", return_value=delta),
        ):
            for tool, expected_track, effective, reasons, review in cases:
                with self.subTest(tool=tool, track=expected_track):
                    args = {"prompt": "test", "cwd": self.cwd, "allowed_paths": ["a"]}
                    if expected_track is not None:
                        args["execution_track"] = expected_track
                    result = run_server._call_tool(self.client, tool, args)
                    if tool == "codex-start-task":
                        deadline = time.monotonic() + 5
                        job = self.client.task_status(result["job_id"])
                        while job["status"] == "running" and time.monotonic() < deadline:
                            time.sleep(0.01)
                            job = self.client.task_status(result["job_id"])
                        self.assertEqual(job["status"], "completed", job.get("error"))
                        result = job["result"]
                    if expected_track is None:
                        self.assertNotIn("track_audit", result)
                    else:
                        self.assertEqual(result["track_audit"]["effective_track"], effective)
                        self.assertEqual(result["track_audit"]["reason_codes"], reasons)
                        self.assertIs(result["track_audit"]["requires_review"], review)
                    record = json.loads(self.client.telemetry.path.read_text(encoding="utf-8").splitlines()[-1])
                    self.assertEqual(record["tool"], resolve_public_tool_name(tool))
                    self.assertEqual(record["execution_track"], effective)
                    self.assertEqual(record["track_reasons"], reasons)


if __name__ == "__main__":
    unittest.main()
