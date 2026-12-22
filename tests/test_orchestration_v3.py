"""Comprehensive tests for Orchestration v3 (L1 Profiles/Routing/Prefs v4, L2 Context Pack/Waves/Smart Review, L3 Decision Cards/Playbook)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest import mock

from codex_mcp.client import CodexAppServerClient
from codex_mcp.context_pack import (
    parse_cross_exam_response,
    validate_and_build_blind_plan_prompt,
    validate_and_build_cross_exam_prompt,
    validate_context_pack,
)
from codex_mcp.decision_cards import build_decision_card
from codex_mcp.git_audit import collect_artifact_context, collect_review_context
from codex_mcp.playbook import PlaybookStore
from codex_mcp.prefs import DEFAULT_PREFS, read_prefs, write_prefs
from codex_mcp.profiles import BUILTIN_PROFILE_IDS, ProfileStore, validate_profile
from codex_mcp.routing import compute_elastic_effort, decide_route, get_routing_policy
from codex_mcp.sidebar_state import get_last_sidebar_invocation, record_sidebar_invocation
from codex_mcp.telemetry import TelemetryStore
from codex_mcp.waves import WaveManager, plan_wave_layers
import run_server


class TestL1DomainProfiles(unittest.TestCase):
    def test_builtin_profiles_and_auto_matching(self) -> None:
        with TemporaryDirectory() as tmp:
            store = ProfileStore(Path(tmp) / "profiles")
            profiles = store.list_profiles()
            self.assertEqual({p["id"] for p in profiles}, set(BUILTIN_PROFILE_IDS))
            self.assertEqual(len(profiles), 6)

            cases = [
                ("Fix intermittent deadlock and race condition crash in worker pool", None, "deep_debugging"),
                ("Draft NeurIPS paper rebuttal and verify BibTeX citations", ["manuscript.tex"], "research_writing"),
                ("Build PyTorch evaluation pipeline and benchmark metrics", ["eval.ipynb"], "data_ai_automation"),
                ("Audit OAuth permission boundary and XSS vulnerability", ["auth_policy.py"], "security_audit"),
                ("Implement new REST endpoint and TypeScript dashboard component", ["src/app.ts"], "software_engineering"),
                ("Compare product roadmap tradeoffs for Q3", None, "general_auto"),
            ]
            for summary, paths, expected_id in cases:
                with self.subTest(expected=expected_id):
                    prof, meta = store.resolve_profile(task_summary=summary, target_paths=paths)
                    self.assertEqual(prof["id"], expected_id)
                    self.assertGreater(meta["confidence"], 0.4)

    def test_custom_user_and_repo_profiles_crud_and_guards(self) -> None:
        with TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "user_profiles"
            repo_dir = Path(tmp) / "repo"
            (repo_dir / ".agy-codex" / "profiles").mkdir(parents=True)
            store = ProfileStore(user_dir)

            # Repo-local profile hot-loads without mutating user dir
            (repo_dir / ".agy-codex" / "profiles" / "quant_backtest.json").write_text(
                json.dumps({
                    "id": "quant_backtest",
                    "name": "Quant Backtest",
                    "default_pattern": "adversarial_codesign",
                    "match_signals": {"keywords": ["sharpe", "backtest", "alpha"]},
                }),
                encoding="utf-8",
            )
            prof, meta = store.resolve_profile(task_summary="Run alpha backtest sharpe audit", cwd=str(repo_dir))
            self.assertEqual(prof["id"], "quant_backtest")
            self.assertEqual(prof["source"], "repo")
            self.assertEqual(meta["source"], "auto_matched")

            # Save + list + delete custom user profile
            saved = store.save_profile({
                "id": "video_storyboard",
                "name": "Video Storyboard",
                "name_zh": "视频脚本与分镜",
                "default_pattern": "producer_critic",
                "match_signals": {"keywords": ["storyboard", "分镜"]},
                "verification": {"mode": "artifact_rubric", "reviewer_role": "skeptic", "blocker_rubric": ["Beat drift"]},
            })
            self.assertEqual(saved["id"], "video_storyboard")
            self.assertEqual(saved["source"], "user")
            self.assertIsNotNone(store.get_profile("video_storyboard"))

            # Cannot overwrite or delete built-in profiles
            with self.assertRaisesRegex(ValueError, "built-in"):
                store.save_profile({"id": "software_engineering", "name": "Hijack"})
            with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                store.delete_profile("security_audit")
            with self.assertRaisesRegex(ValueError, "reserved"):
                validate_profile({"id": "auto", "name": "Auto"})

            deleted = store.delete_profile("video_storyboard")
            self.assertTrue(deleted["deleted"])
            self.assertIsNone(store.get_profile("video_storyboard"))


class TestL1PrefsV4AndRoutingV3(unittest.TestCase):
    def test_sidebar_invocation_preserves_milliseconds_within_boot_second(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sidebar.json"
            with mock.patch("codex_mcp.sidebar_state.time.time", return_value=1_700_000_000.875):
                record_sidebar_invocation(path, "chat:active")
            self.assertEqual(get_last_sidebar_invocation(path)["started_at_ms"], 1_700_000_000_875)

    def test_v4_migration_from_v3_preserves_sessions_and_maps_strategy(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.json"
            path.write_text(
                json.dumps({
                    "schema_version": 3,
                    "codex_enabled": True,
                    "delegation_strategy": "codex_first",
                    "session_overrides": {
                        "chat:bal": {"codex_enabled": True, "delegation_strategy": "balanced"},
                        "chat:cf": {"codex_enabled": False, "delegation_strategy": "codex_first"},
                    },
                }),
                encoding="utf-8",
            )
            global_p = read_prefs(path)
            self.assertEqual(global_p["collaboration_intensity"], "strict")
            self.assertEqual(global_p["default_profile"], "auto")
            self.assertEqual(global_p["default_autonomy"], "checkpoint")
            self.assertEqual(global_p["quota_elasticity"], {"enabled": False, "mode": "balanced"})
            self.assertNotIn("delegation_strategy", global_p)

            self.assertEqual(read_prefs(path, session_key="chat:bal")["collaboration_intensity"], "standard")
            self.assertEqual(read_prefs(path, session_key="chat:cf")["collaboration_intensity"], "strict")

            # Writing persists clean Schema v4 with zero legacy delegation_strategy
            write_prefs(path, {"default_autonomy": "autopilot"})
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], 4)
            self.assertNotIn("delegation_strategy", json.dumps(saved))

            # Day-1 v4 strictly rejects legacy delegation_strategy updates
            with self.assertRaises(ValueError):
                write_prefs(path, {"delegation_strategy": "balanced"})

    def test_routing_v3_patterns_and_quota_elasticity(self) -> None:
        policy = get_routing_policy()
        self.assertEqual(policy["policy_version"], "v3")
        self.assertEqual(policy["schema_version"], 4)

        # Disabled -> solo_fast local
        off = decide_route(task_summary="Refactor auth", codex_enabled=False, risk_level="high")
        self.assertEqual(off["collaboration_pattern"], "solo_fast")
        self.assertFalse(off["require_codex"])

        # Simple low-risk -> solo_fast local
        simple = decide_route(task_summary="Fix typo in readme", estimated_files=1, estimated_lines=5)
        self.assertEqual(simple["collaboration_pattern"], "solo_fast")
        self.assertFalse(simple["require_codex"])

        # Multi-subtask -> wave_dag
        wave = decide_route(
            task_summary="Implement 3 independent API services",
            subtask_count=3,
            estimated_files=6,
            estimated_lines=300,
            risk_signals=["public_contract"],
        )
        self.assertEqual(wave["collaboration_pattern"], "wave_dag")
        self.assertEqual(wave["execution_track"], "wave")
        self.assertTrue(wave["require_contract_lock"])
        self.assertTrue(wave["require_codex"])

        # Security audit -> high risk floor + adversarial_codesign + threat_model
        sec = decide_route(task_summary="Audit OAuth token handling", estimated_files=1, estimated_lines=10)
        self.assertEqual(sec["profile"]["id"], "security_audit")
        self.assertEqual(sec["risk_level"], "high")
        self.assertEqual(sec["collaboration_pattern"], "adversarial_codesign")
        self.assertTrue(sec["require_blind_plan"])
        self.assertTrue(sec["enable_cross_exam"])

        # Research writing outside git -> artifact_rubric + producer_critic
        paper = decide_route(
            task_summary="Write ICML paper introduction and verify citations",
            estimated_files=1,
            estimated_lines=200,
            has_git_repo=False,
        )
        self.assertEqual(paper["profile"]["id"], "research_writing")
        self.assertEqual(paper["profile"]["verification_mode"], "artifact_rubric")
        self.assertEqual(paper["collaboration_pattern"], "producer_critic")

        # Quota elasticity trims effort in amber/red zones & honors playbook elevation
        base = {"plan": "high", "execute": "xhigh", "review": "high"}
        curve = DEFAULT_PREFS["auto_effort_by_stage"]
        red_med = compute_elastic_effort(
            base_efforts=base,
            profile_effort_curve={"low": curve, "medium": curve, "high": base},
            risk_level="medium",
            quota_elasticity={"enabled": True, "mode": "balanced"},
            codex_5h_remaining=15,
            codex_weekly_remaining=50,
            agy_5h_remaining=80,
        )
        self.assertEqual(red_med["quota_zone"], "red")
        self.assertTrue(red_med["elasticity_applied"])
        self.assertEqual(red_med["efforts"], {"plan": "medium", "execute": "high", "review": "medium"})

        agy_low = compute_elastic_effort(
            base_efforts=base,
            profile_effort_curve={"low": curve, "medium": curve, "high": base},
            risk_level="medium",
            codex_5h_remaining=85,
            codex_weekly_remaining=80,
            agy_5h_remaining=18,
            playbook_hints={"elevate_review_effort": True},
        )
        self.assertEqual(agy_low["quota_zone"], "green")
        self.assertEqual(agy_low["efforts"]["review"], "xhigh")
        self.assertIn("agy_low", agy_low["workload_shift_hint"])


class TestL2ContextPackWavesAndSmartReview(unittest.TestCase):
    def test_blind_plan_v2_allows_user_engineering_terms_and_blocks_meta_leakage(self) -> None:
        # Legitimate user phrasing must NOT be falsely rejected in v2!
        prompt, source = validate_and_build_blind_plan_prompt(
            user_request="第一步重构为模块化架构，新增字段 status，use SQLite instead of Redis.",
            constraints=["Zero external runtime dependencies"],
            context_pack={
                "repo_topology": "codex_mcp/ (routing.py, profiles.py)",
                "symbol_signatures": ["def decide_route(...) -> dict"],
                "measured_metrics": {"latency_ms": 4},
            },
        )
        self.assertEqual(source, "verbatim_input")
        self.assertIn("新增字段 status", prompt)
        self.assertIn("repo_topology", prompt)

        # Explicit orchestrator meta-leakage is STILL blocked everywhere
        with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
            validate_and_build_blind_plan_prompt(user_request="Compare with Plan A and tell me if you agree.")
        with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
            validate_and_build_blind_plan_prompt(
                user_request="Design caching.",
                constraints=["Use Redis as the shared cache."],
            )
        with self.assertRaisesRegex(ValueError, "^BLIND_PLAN_ANCHORING_REJECTED:"):
            validate_and_build_blind_plan_prompt(
                user_request="Design caching.",
                context_pack={"repo_topology": "I propose we adopt Plan A here."},
            )
        with self.assertRaisesRegex(ValueError, "^CONTEXT_PACK_INVALID:"):
            validate_context_pack({"unknown_key": "nope"})

    def test_cross_exam_prompt_and_parser(self) -> None:
        prompt, count = validate_and_build_cross_exam_prompt(
            dispute_points=[
                {
                    "id": "storage",
                    "dimension": "Persistence store",
                    "option_a": "SQLite WAL",
                    "option_b": "JSON atomic file",
                }
            ],
            consensus_summary="Keep zero third-party deps.",
        )
        self.assertEqual(count, 1)
        self.assertIn("Persistence store", prompt)
        parsed = parse_cross_exam_response(
            '```json\n{"fork_verdicts":[{"id":"storage","chosen":"hybrid","strongest_counterargument":"Two files","failure_mode_if_wrong":"Lock contention","hybrid_proposal":"JSON for prefs, SQLite for decisions","reversible":false}],"hidden_risks":["Windows rename race"]}\n```'
        )
        self.assertTrue(parsed["structured"])
        self.assertEqual(parsed["fork_verdicts"][0]["chosen"], "hybrid")
        self.assertFalse(parsed["fork_verdicts"][0]["reversible"])
        self.assertEqual(parsed["hidden_risks"], ["Windows rename race"])

    def test_wave_dag_validation_and_concurrent_execution(self) -> None:
        # Cycle rejection
        with self.assertRaisesRegex(ValueError, "^WAVE_CYCLE_DETECTED:"):
            plan_wave_layers([
                {"id": "a", "title": "A", "prompt": "do a", "allowed_paths": ["a.py"], "depends_on": ["b"]},
                {"id": "b", "title": "B", "prompt": "do b", "allowed_paths": ["b.py"], "depends_on": ["a"]},
            ])
        # Concurrent overlapping write scopes rejected
        with self.assertRaisesRegex(ValueError, "^WAVE_SCOPE_OVERLAP:"):
            plan_wave_layers([
                {"id": "a", "title": "A", "prompt": "do a", "allowed_paths": ["src/"]},
                {"id": "b", "title": "B", "prompt": "do b", "allowed_paths": ["src/api.py"]},
            ])
        # Same path allowed across sequential layers via depends_on!
        layers = plan_wave_layers([
            {"id": "a", "title": "A", "prompt": "do a", "allowed_paths": ["src/a.py"]},
            {"id": "b", "title": "B", "prompt": "do b", "allowed_paths": ["src/b.py"]},
            {"id": "c", "title": "C", "prompt": "do c", "allowed_paths": ["src/a.py"], "depends_on": ["a", "b"]},
        ])
        self.assertEqual([[s["id"] for s in layer] for layer in layers], [["a", "b"], ["c"]])

        # Execute WaveManager with fake fast jobs
        wm = WaveManager()
        self.addCleanup(wm.shutdown)
        jobs: dict[str, dict] = {}
        started_order: list[str] = []

        def fake_start(**kwargs):
            jid = f"job-{len(jobs) + 1}"
            started_order.append(kwargs["prompt"].splitlines()[0])
            jobs[jid] = {
                "job_id": jid,
                "status": "completed",
                "model": "gpt-6.2-sol",
                "reasoning_effort": "high",
                "thread_id": f"th-{jid}",
                "elapsed_ms": 12,
                "result": {
                    "text": "ok",
                    "changed_files": [{"path": kwargs["allowed_paths"][0], "status": "M"}],
                    "total_changed_lines": 10,
                    "scope_violations": [],
                },
            }
            return {"job_id": jid, "model": "gpt-6.2-sol", "reasoning_effort": "high"}

        initial = wm.dispatch_wave(
            start_task_fn=fake_start,
            task_status_fn=lambda jid, wait_sec=0: jobs[jid],
            cancel_task_fn=lambda jid: {"cancelled": True},
            cwd=".",
            contract_lock="Interface Foo(x: int) -> str",
            subtasks=[
                {"id": "a", "title": "Mod A", "prompt": "write a", "allowed_paths": ["src/a.py"]},
                {"id": "b", "title": "Mod B", "prompt": "write b", "allowed_paths": ["src/b.py"]},
                {"id": "c", "title": "Integrate", "prompt": "wire c", "allowed_paths": ["src/c.py"], "depends_on": ["a", "b"]},
            ],
            poll_interval_sec=0.01,
        )
        final = wm.get_status(initial["wave_id"], wait_sec=5)
        self.assertEqual(final["status"], "completed")
        self.assertEqual(final["aggregated"]["completed_count"], 3)
        self.assertEqual(final["aggregated"]["total_changed_lines"], 30)
        self.assertEqual(len(final["aggregated"]["changed_files"]), 3)
        # Ensure Layer 1 started after Layer 0
        self.assertIn("Subtask: c", started_order[-1])

    def test_smart_diff_deprioritizes_lockfiles_and_artifact_context_works_non_git(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Non-git artifact review
            (root / "paper.md").write_text("# Title\nClaim: 100x faster.\n", encoding="utf-8")
            art = collect_artifact_context(str(root), artifact_paths=["paper.md"], artifact_text="Inline note")
            self.assertEqual(len(art["artifacts"]), 1)
            self.assertIn("Claim: 100x faster.", art["artifacts"][0]["preview"])
            self.assertEqual(art["inline_text"], "Inline note")
            with self.assertRaises(ValueError):
                collect_artifact_context(str(root), artifact_paths=["../outside.txt"])

            # Smart git diff budgeting protects core .py over giant package-lock.json
            subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
            (root / "package-lock.json").write_text("base\n", encoding="utf-8")
            (root / "core.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(root), "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-qm", "init"],
                check=True,
            )
            (root / "package-lock.json").write_text("noise\n" * 4000, encoding="utf-8")
            (root / "core.py").write_text("def f():\n    return 42\n", encoding="utf-8")
            ctx = collect_review_context(str(root), max_diff_chars=2000)
            self.assertIn("return 42", ctx["diff_text"])
            self.assertIn("package-lock.json", ctx["diff_budget_meta"]["omitted_generated_files"])


class TestL3DecisionCardsPlaybookAndMcpTools(unittest.TestCase):
    def test_first_pass_rate_only_counts_scored_first_rounds(self) -> None:
        with TemporaryDirectory() as tmp:
            playbook = PlaybookStore(Path(tmp) / "playbook.json")
            telemetry = TelemetryStore(Path(tmp) / "telemetry.jsonl")
            profile = "software_engineering"
            review = {"tool": "codex_review", "status": "completed", "profile_id": profile}
            legacy = [{**review, "blocker_count": 1, "cross_model_verified": True}] * 21
            scored = [
                {**review, "review_verdict": "pass"},
                {**review, "review_verdict": "pass", "review_round": None},
                {**review, "review_verdict": "fail", "review_round": 1},
                *[{**review, "review_verdict": "fail", "review_round": r} for r in (0, 2, "bad")],
                {**review, "review_verdict": "unknown"},
                {**review, "review_verdict": "fail", "status": "failed"},
            ]
            for records, count, rate in ((legacy, 0, None), (scored + legacy, 3, 0.667)):
                hints = playbook.compute_closed_loop_hints(cwd=None, profile_id=profile, telemetry_records=records)
                self.assertEqual(hints["round1_reviews"], count)
                self.assertEqual(hints["first_pass_rate"], rate)
                self.assertFalse(hints["elevate_review_effort"])
                telemetry.path.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
                stats = telemetry.get_snapshot()["stats"]
                summary = stats["quality_summary"]
                self.assertEqual(summary["total_reviews"], 21 if not count else 28)
                self.assertEqual(summary["total_blockers"], 21)
                self.assertEqual(summary["cross_model_reviews"], 21)
                for bucket in (summary, stats["by_profile"][0]):
                    self.assertEqual(bucket["round1_reviews"], count)
                    self.assertEqual(bucket["first_pass_rate"], 66.7 if count else None)

    def test_decision_card_folds_consensus_and_sorts_irreversible_first(self) -> None:
        card = build_decision_card(
            goal="Upgrade scheduling kernel",
            profile_id="software_engineering",
            consensus_points=["Keep zero dependencies", "Never auto-push"],
            forks=[
                {
                    "id": "naming",
                    "dimension": "Label naming",
                    "option_a": "Bias",
                    "option_b": "Tilt",
                    "reversible": True,
                },
                {
                    "id": "schema",
                    "dimension": "Prefs schema version",
                    "option_a": "Keep v3",
                    "option_b": "Day-1 v4",
                    "reversible": False,
                },
            ],
            cross_exam_result={
                "fork_verdicts": [
                    {
                        "id": "schema",
                        "chosen": "option_b",
                        "strongest_counterargument": "Legacy tests need update",
                        "failure_mode_if_wrong": "Old prefs files fail load",
                        "hybrid_proposal": "",
                        "reversible": False,
                    }
                ],
                "hidden_risks": ["Verify on-read migration from v1-v3"],
            },
        )
        self.assertEqual(card["forks"][0]["id"], "schema")
        self.assertEqual(card["forks"][0]["recommendation"], "option_b")
        self.assertEqual(card["irreversible_fork_count"], 1)
        self.assertIn("Day-1 v4", card["ask_question_payload"][0]["options"][0])
        self.assertTrue(card["ask_question_payload"][0]["options"][0].startswith("(Recommended)"))
        self.assertIn("Verify on-read migration", card["markdown"])

    def test_closed_loop_playbook_and_mcp_tool_roundtrip(self) -> None:
        with TemporaryDirectory() as tmp:
            env = {
                "CODEX_TELEMETRY_FILE": str(Path(tmp) / "telemetry.jsonl"),
                "CODEX_QUOTA_DECISIONS_DB": str(Path(tmp) / "decisions.db"),
            }
            with mock.patch.dict(os.environ, env):
                client = CodexAppServerClient()
                self.addCleanup(client.shutdown)
                client.set_prefs({"codex_enabled": True})

                # Record 3 round-1 review failures with recurring edge_case blockers -> triggers closed-loop elevation!
                for idx in range(3):
                    cid = client.telemetry.start_call(
                        tool="codex_review", model="gpt-6.2-sol", reasoning_effort="medium",
                        sandbox="read-only", cwd=tmp, prompt=f"rev {idx}",
                        profile_id="software_engineering", review_round=1,
                    )
                    client.telemetry.finish_call(
                        cid, status="completed", profile_id="software_engineering",
                        review_verdict="fail", blocker_count=2, blocker_categories=["edge_case"],
                        review_round=1, cross_model_verified=True,
                    )

                # Test codex-route via MCP handle_message
                route_res = run_server.handle_message(client, {
                    "method": "tools/call",
                    "params": {
                        "name": "codex-route",
                        "arguments": {
                            "session_key": "chat-v3",
                            "cwd": tmp,
                            "task_summary": "Implement new backend cache endpoint",
                            "estimated_files": 4,
                            "estimated_lines": 200,
                            "risk_level": "medium",
                        },
                    },
                })
                self.assertFalse(route_res.get("isError", False))
                sc = route_res["structuredContent"]
                self.assertEqual(sc["policy_version"], "v3")
                self.assertEqual(sc["profile"]["id"], "software_engineering")
                self.assertTrue(sc["playbook_hints"]["elevate_review_effort"])
                self.assertTrue(sc["require_verifier_tests"])
                self.assertEqual(sc["effort_budget"]["efforts"]["review"], "max")  # elevated from xhigh -> max!
                self.assertEqual(sc["three_stage_plan"]["verify"]["codex_effort"], "max")
                self.assertIn("reasoning_effort='max'", sc["next_steps"][-1])

                # Test agy-codex-profiles + agy-codex-app-playbook + agy-codex-build-decision-card
                prof_res = run_server.handle_message(client, {
                    "method": "tools/call",
                    "params": {"name": "agy-codex-profiles", "arguments": {"action": "list"}},
                })
                self.assertEqual(prof_res["structuredContent"]["builtin_count"], 6)

                pb_res = run_server.handle_message(client, {
                    "method": "tools/call",
                    "params": {
                        "name": "agy-codex-app-playbook",
                        "arguments": {"action": "update", "cwd": tmp, "conventions": ["Use pytest"]},
                    },
                })
                self.assertTrue(pb_res["structuredContent"]["ok"])
                self.assertEqual(pb_res["structuredContent"]["playbook"]["conventions"], ["Use pytest"])

                card_res = run_server.handle_message(client, {
                    "method": "tools/call",
                    "params": {
                        "name": "agy-codex-build-decision-card",
                        "arguments": {"session_key": "chat-v3", "goal": "Ship v3", "consensus_points": ["Use Python"]},
                    },
                })
                self.assertFalse(card_res.get("isError", False))
                self.assertEqual(card_res["structuredContent"]["consensus_count"], 1)

                # Test artifact_rubric review through client.review with mocked turn
                (Path(tmp) / "rfc.md").write_text("# RFC\nProposal details.\n", encoding="utf-8")
                with mock.patch.object(
                    client,
                    "_execute_turn",
                    return_value={
                        "text": '```json\n{"verdict":"pass","summary":"Solid RFC","blockers":[],"suggestions":[],"blocker_categories":[],"missing_evidence":[]}\n```',
                        "model": "gpt-6.2-sol",
                        "reasoning_effort": "high",
                        "cwd": tmp,
                    },
                ):
                    rev = client.review(
                        cwd=tmp,
                        acceptance_criteria="Logical completeness",
                        review_mode="artifact_rubric",
                        profile_id="research_writing",
                        artifact_paths=["rfc.md"],
                        evidence={"sources_or_citations": ["Smith 2025"]},
                        producer_model="antigravity",
                    )
                self.assertEqual(rev["verdict"], "pass")
                self.assertEqual(rev["review_mode"], "artifact_rubric")
                self.assertEqual(rev["reviewer_role"], "peer_reviewer")
                self.assertTrue(rev["cross_model_verified"])

    def test_resolve_execution_options_applies_live_quota_elasticity(self) -> None:
        with TemporaryDirectory() as tmp:
            env = {
                "CODEX_TELEMETRY_FILE": str(Path(tmp) / "telemetry.jsonl"),
                "CODEX_QUOTA_DECISIONS_DB": str(Path(tmp) / "decisions.db"),
            }
            with mock.patch.dict(os.environ, env):
                client = CodexAppServerClient()
                self.addCleanup(client.shutdown)
                prefs = {
                    "mode": "auto",
                    "primary_model": "gpt-6.2-sol",
                    "auto_primary_model": "gpt-6.2-sol",
                    "auto_review_model": "",
                    "manual_reasoning_effort": "medium",
                    "block_high_cost_models": True,
                    "auto_effort_by_stage": {"plan": "xhigh", "execute": "high", "review": "high"},
                    "quota_elasticity": {"enabled": True, "mode": "balanced"},
                }
                # Green zone -> keeps configured stage baselines intact
                with mock.patch.object(
                    client,
                    "get_cached_rate_limits",
                    return_value={"available": True, "primary": {"remaining_percent": 90}, "secondary": {"remaining_percent": 80}},
                ):
                    _, eff_plan = client._resolve_execution_options(None, None, stage="plan", prefs=prefs)
                    _, eff_exec = client._resolve_execution_options(None, None, stage="execute", prefs=prefs)
                self.assertEqual(eff_plan, "xhigh")
                self.assertEqual(eff_exec, "high")

                # Amber zone (balanced) -> trims plan & review by -1, keeps execute
                with mock.patch.object(
                    client,
                    "get_cached_rate_limits",
                    return_value={"available": True, "primary": {"remaining_percent": 35}, "secondary": {"remaining_percent": 60}},
                ):
                    _, eff_plan = client._resolve_execution_options(None, None, stage="plan", prefs=prefs)
                    _, eff_exec = client._resolve_execution_options(None, None, stage="execute", prefs=prefs)
                    _, eff_rev = client._resolve_execution_options(None, None, stage="review", prefs=prefs)
                    # Explicit override still wins
                    _, eff_explicit = client._resolve_execution_options(None, "xhigh", stage="plan", prefs=prefs)
                self.assertEqual(eff_plan, "high")
                self.assertEqual(eff_exec, "high")
                self.assertEqual(eff_rev, "medium")
                self.assertEqual(eff_explicit, "xhigh")

                # Red zone (conservative) -> trims by -2
                prefs_cons = {**prefs, "quota_elasticity": {"enabled": True, "mode": "conservative"}}
                with mock.patch.object(
                    client,
                    "get_cached_rate_limits",
                    return_value={"available": True, "primary": {"remaining_percent": 10}, "secondary": {"remaining_percent": 20}},
                ):
                    _, eff_plan = client._resolve_execution_options(None, None, stage="plan", prefs=prefs_cons)
                    _, eff_exec = client._resolve_execution_options(None, None, stage="execute", prefs=prefs_cons)
                self.assertEqual(eff_plan, "medium")
                self.assertEqual(eff_exec, "low")

                # Disabled elasticity -> keeps exact baseline even in red zone
                prefs_off = {**prefs, "quota_elasticity": {"enabled": False, "mode": "conservative"}}
                with mock.patch.object(
                    client,
                    "get_cached_rate_limits",
                    return_value={"available": True, "primary": {"remaining_percent": 10}, "secondary": {"remaining_percent": 10}},
                ):
                    _, eff_plan = client._resolve_execution_options(None, None, stage="plan", prefs=prefs_off)
                self.assertEqual(eff_plan, "xhigh")


if __name__ == "__main__":
    unittest.main()
