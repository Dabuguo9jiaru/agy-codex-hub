"""Unit and MCP-boundary tests for unified two-stage Neon + Astra Domain Profiles & /codex-profile."""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import run_server
from codex_mcp.client import CodexAppServerClient
from codex_mcp.prefs import read_prefs, write_prefs
from codex_mcp.profiles import (
    AGY_RECOMMENDED_MODELS,
    BUILTIN_PROFILE_MAP,
    DEFAULT_ANTI_BLOAT_DIRECTIVE,
    DEFAULT_REVIEW_GATE_DIRECTIVE,
    ProfileStore,
    parse_agy_recommendation,
    resolve_profile_two_stage,
)


class TestTwoStageDomainProfiles(unittest.TestCase):
    def test_all_six_builtin_profiles_have_tailored_two_stage_workflows(self):
        self.assertEqual(len(BUILTIN_PROFILE_MAP), 6)
        se = BUILTIN_PROFILE_MAP["software_engineering"]["two_stage_workflow"]
        self.assertEqual(se["design"]["agy_model"], "Gemini Neon (High)")
        self.assertEqual(se["design"]["codex_model"], "gpt-6.3-astra")
        self.assertEqual(se["design"]["codex_effort"], "high")
        self.assertEqual(se["delivery"]["execute_owner"], "codex")
        self.assertEqual(se["delivery"]["codex_effort"], "high")
        self.assertEqual(se["delivery"]["review_codex_effort"], "xhigh")
        self.assertTrue(se["delivery"]["non_blocking_pass"])

        # Research writing recommends Gemini Carbon (High) as primary planner/writer/reviser
        # and enforces work-order execution & receipt audit without turning prose into a lab report
        rw = BUILTIN_PROFILE_MAP["research_writing"]["two_stage_workflow"]
        self.assertEqual(rw["design"]["agy_model"], "Gemini Carbon (High)")
        self.assertEqual(rw["delivery"]["review_agy_model"], "Gemini Carbon (High)")
        self.assertEqual(rw["delivery"]["execute_owner"], "antigravity")
        self.assertEqual(rw["delivery"]["review_codex_effort"], "xhigh")
        self.assertIn("工程书", rw["anti_bloat_directive"])
        self.assertIn("实验报告", rw["anti_bloat_directive"])
        self.assertIn("数据合规", rw["review_gate_directive"])

        # Security audit uses xhigh for both design red-team audit and final review
        sec = BUILTIN_PROFILE_MAP["security_audit"]["two_stage_workflow"]
        self.assertEqual(sec["design"]["codex_effort"], "xhigh")
        self.assertEqual(sec["delivery"]["codex_effort"], "high")
        self.assertEqual(sec["delivery"]["review_codex_effort"], "xhigh")

        # General auto stays lightweight (medium design audit, high review)
        gen = BUILTIN_PROFILE_MAP["general_auto"]["two_stage_workflow"]
        self.assertEqual(gen["design"]["codex_effort"], "medium")
        self.assertEqual(gen["delivery"]["execute_owner"], "antigravity")
        self.assertEqual(gen["delivery"]["review_codex_effort"], "high")

        # Data & AI uses high review by default
        da = BUILTIN_PROFILE_MAP["data_ai_automation"]["two_stage_workflow"]
        self.assertEqual(da["delivery"]["review_codex_effort"], "high")

        # Every built-in profile declares all 3 distinct stage titles without UI discipline clutter
        for pid, prof in BUILTIN_PROFILE_MAP.items():
            wf = prof["two_stage_workflow"]
            self.assertTrue(wf["design"]["title_zh"], pid)
            self.assertTrue(wf["delivery"]["develop_title_zh"], pid)
            self.assertTrue(wf["delivery"]["verify_title_zh"], pid)
            self.assertNotIn("无阻塞即放行", wf["delivery"]["review_task_zh"])
            self.assertNotIn("防膨胀", wf["delivery"]["execute_task_zh"])

    def test_agy_recommendations_and_freeform_overrides(self):
        self.assertEqual(AGY_RECOMMENDED_MODELS, (
            "Gemini Neon (XHigh)", "Gemini Neon (High)", "Gemini Neon (Medium)", "Gemini Neon (Low)",
            "Gemini Helium (High)", "Gemini Helium (Medium)", "Gemini Helium (Low)",
            "Gemini Carbon (High)", "Orchestrator (Neon)", "Claude Opus 5.5",
        ))
        for raw, model, effort in (
            ("Gemini Neon (XHigh)", "Gemini Neon", "XHigh"),
            ("Gemini Helium (Low)", "Gemini Helium", "Low"),
            ("Orchestrator (Neon)", "Orchestrator (Neon)", "High"),
            ("Gemini Flash", "Gemini Flash", "High"),
            ("Custom Model", "Custom Model", "High"),
        ):
            with self.subTest(raw=raw):
                merged = resolve_profile_two_stage(BUILTIN_PROFILE_MAP["general_auto"], {"design_agy_model": raw})
                self.assertEqual(merged["design"]["agy_model"], raw)
                self.assertEqual(parse_agy_recommendation(raw), {"raw": raw, "model": model, "effort": effort})

    def test_parse_agy_recommendation_splits_model_and_thinking_effort(self):
        self.assertEqual(
            parse_agy_recommendation("Gemini Neon (High)"),
            {"raw": "Gemini Neon (High)", "model": "Gemini Neon", "effort": "High"},
        )
        self.assertEqual(
            parse_agy_recommendation("Gemini Neon (Medium)"),
            {"raw": "Gemini Neon (Medium)", "model": "Gemini Neon", "effort": "Medium"},
        )
        self.assertEqual(
            parse_agy_recommendation("Claude Opus 5.5"),
            {"raw": "Claude Opus 5.5", "model": "Claude Opus 5.5", "effort": "High"},
        )

    def test_resolve_profile_two_stage_merges_overrides(self):
        se_prof = BUILTIN_PROFILE_MAP["software_engineering"]
        merged = resolve_profile_two_stage(
            se_prof,
            {
                "design_agy_model": "Gemini Neon (Medium)",
                "execute_codex_model": "gpt-6.2-sol",
                "review_codex_effort": "max",
            },
        )
        self.assertEqual(merged["design"]["agy_model"], "Gemini Neon (Medium)")
        self.assertEqual(merged["design"]["codex_model"], "gpt-6.3-astra")
        self.assertEqual(merged["delivery"]["codex_model"], "gpt-6.2-sol")
        self.assertEqual(merged["delivery"]["codex_effort"], "high")
        self.assertEqual(merged["delivery"]["review_codex_effort"], "max")

    def test_session_profile_leaves_overlay_global_and_reset_to_inheritance(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.json"
            profiles = {f"p{i}": {"design_codex_effort": "high"} for i in range(32)}
            write_prefs(path, {"profile_model_overrides": profiles})
            for removal in (None, {}):
                write_prefs(path, {"profile_model_overrides": {
                    "p31": {"review_codex_effort": "max"}, "extra": {"execute_codex_effort": "low"},
                }}, session_key="chat:one")
                write_prefs(path, {"profile_model_overrides": {"p31": {"design_codex_effort": "medium"}}})
                merged = read_prefs(path, session_key="chat:one")["profile_model_overrides"]
                self.assertEqual(len(merged), 32)
                self.assertEqual(merged["p31"], {"design_codex_effort": "medium", "review_codex_effort": "max"})
                self.assertEqual(merged["extra"], {"execute_codex_effort": "low"})
                reset = write_prefs(path, {"profile_model_overrides": {"p31": removal, "extra": removal}},
                                    session_key="chat:one")
                self.assertFalse(reset["has_session_override"])
                self.assertEqual(reset["profile_model_overrides"], read_prefs(path)["profile_model_overrides"])

    def test_legacy_v4_execution_bias_and_active_custom_mode_migrate_cleanly(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.json"
            path.write_text(
                json.dumps({
                    "schema_version": 4,
                    "codex_enabled": True,
                    "active_custom_mode": "neon_astra_wave",
                    "execution_bias": "agy_heavy",
                    "session_overrides": {
                        "conv-old-1": {
                            "codex_enabled": True,
                            "active_custom_mode": "neon_astra_wave",
                            "execution_bias": "codex_heavy",
                        },
                    },
                }),
                encoding="utf-8",
            )
            g = read_prefs(path)
            self.assertEqual(g["collaboration_intensity"], "light")
            self.assertNotIn("execution_bias", g)
            self.assertNotIn("active_custom_mode", g)

            s = read_prefs(path, session_key="conv-old-1")
            self.assertEqual(s["collaboration_intensity"], "strict")
            self.assertNotIn("active_custom_mode", s)


class TestTwoStageClientAndMcpBoundary(unittest.TestCase):
    def test_profile_model_overrides_and_disciplines_and_codex_profile_launcher(self):
        with TemporaryDirectory() as tmp:
            telemetry = str(Path(tmp) / "telemetry.jsonl")
            with mock.patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": telemetry}, clear=False):
                client = CodexAppServerClient()
                try:
                    # 1. Save a custom two-stage Domain Profile via agy-codex-profiles
                    custom_prof = {
                        "id": "frontend_polish",
                        "name": "Frontend Polish",
                        "name_zh": "前端交互精修",
                        "description": "UI polish with Neon leading visual layout and Astra auditing state.",
                        "default_pattern": "spec_split_parallel",
                        "match_signals": {"keywords": ["css", "动画"], "file_patterns": ["*.css", "*.vue"]},
                        "two_stage_workflow": {
                            "design": {
                                "agy_model": "Gemini Neon (High)",
                                "codex_model": "gpt-6.3-astra",
                                "codex_effort": "medium",
                            },
                            "delivery": {
                                "execute_owner": "antigravity",
                                "codex_model": "gpt-6.3-astra",
                                "codex_effort": "high",
                                "review_agy_model": "Gemini Neon (High)",
                                "review_codex_model": "gpt-6.3-astra",
                                "review_codex_effort": "high",
                                "non_blocking_pass": True,
                            },
                        },
                    }
                    save_res = run_server.handle_message(
                        client,
                        {
                            "jsonrpc": "2.0",
                            "id": "prof-save",
                            "method": "tools/call",
                            "params": {
                                "name": "agy-codex-profiles",
                                "arguments": {"action": "save", "profile": custom_prof},
                            },
                        },
                    )
                    self.assertFalse(save_res.get("isError"))
                    self.assertEqual(save_res["structuredContent"]["profile"]["id"], "frontend_polish")

                    # 2. Activate custom profile for session + enable Codex
                    act_res = run_server.handle_message(
                        client,
                        {
                            "jsonrpc": "2.0",
                            "id": "prof-act",
                            "method": "tools/call",
                            "params": {
                                "name": "agy-codex-profiles",
                                "arguments": {
                                    "action": "activate",
                                    "query": "前端交互",
                                    "scope": "session",
                                    "enable_codex": True,
                                    "session_key": "conv-prof-1",
                                },
                            },
                        },
                    )
                    self.assertFalse(act_res.get("isError"))
                    self.assertEqual(act_res["structuredContent"]["default_profile"], "frontend_polish")
                    self.assertTrue(act_res["structuredContent"]["prefs"]["codex_enabled"])

                    # 3. Profile-specific stage model resolution + user override + reset
                    prefs = client.get_prefs(session_key="conv-prof-1")
                    p_model, p_eff = client._resolve_execution_options(
                        None, None, stage="plan", prefs=prefs, profile_id="frontend_polish"
                    )
                    self.assertEqual((p_model, p_eff), ("gpt-6.3-astra", "medium"))

                    client.set_prefs(
                        {"profile_model_overrides": {"frontend_polish": {"review_codex_effort": "xhigh"}}},
                        session_key="conv-prof-1",
                    )
                    prefs_ov = client.get_prefs(session_key="conv-prof-1")
                    _, r_eff = client._resolve_execution_options(
                        None, None, stage="review", prefs=prefs_ov, profile_id="frontend_polish"
                    )
                    self.assertEqual(r_eff, "xhigh")

                    # Reset override via null clears it cleanly
                    prefs_reset = client.set_prefs(
                        {"profile_model_overrides": {"frontend_polish": None}},
                        session_key="conv-prof-1",
                    )
                    self.assertEqual(prefs_reset["profile_model_overrides"], {})
                    self.assertNotIn("profile_model_overrides", prefs_reset["session_override_keys"])

                    # 4. Anti-bloat discipline injected on workspace-write run_task & non-blocking on review
                    captured_prompts: list[str] = []

                    def fake_turn(*, prompt, **kwargs):
                        captured_prompts.append(prompt)
                        return {
                            "thread_id": "th-1",
                            "turn_id": "turn-1",
                            "text": '```json\n{"verdict":"pass","summary":"ok","blockers":[],"suggestions":[],"blocker_categories":[],"missing_evidence":[]}\n```',
                            "model": kwargs.get("model") or "gpt-6.3-astra",
                            "reasoning_effort": kwargs.get("reasoning_effort") or "high",
                            "usage": {},
                        }

                    with mock.patch.object(client, "_execute_turn", side_effect=fake_turn):
                        client.run_task(
                            prompt="Implement helper",
                            cwd=tmp,
                            session_key="conv-prof-1",
                            profile_id="software_engineering",
                        )
                        client.review(
                            cwd=tmp,
                            acceptance_criteria="All tests pass",
                            session_key="conv-prof-1",
                            profile_id="software_engineering",
                        )
                        client.ask(
                            prompt="Audit M1 thesis feasibility and prior art",
                            cwd=tmp,
                            session_key="conv-prof-1",
                            profile_id="research_writing",
                        )
                        client.ask(
                            user_request="Design ablation plan independently",
                            cwd=tmp,
                            mode="blind_plan",
                            session_key="conv-prof-1",
                            profile_id="research_writing",
                        )
                        client.run_task(
                            prompt="Run frozen split ablation per work-order",
                            cwd=tmp,
                            session_key="conv-prof-1",
                            profile_id="research_writing",
                        )
                        client.review(
                            cwd=tmp,
                            acceptance_criteria="Verify citations and test split sealing",
                            review_mode="artifact_rubric",
                            session_key="conv-prof-1",
                            profile_id="research_writing",
                        )
                    self.assertIn(DEFAULT_ANTI_BLOAT_DIRECTIVE, captured_prompts[0])
                    self.assertIn(DEFAULT_REVIEW_GATE_DIRECTIVE, captured_prompts[1])
                    self.assertIn("[Research Audit Focus]", captured_prompts[2])
                    self.assertIn("撞车排查", captured_prompts[2])
                    self.assertNotIn("[Research Audit Focus]", captured_prompts[3])
                    rw_wf = BUILTIN_PROFILE_MAP["research_writing"]["two_stage_workflow"]
                    self.assertIn(rw_wf["anti_bloat_directive"], captured_prompts[4])
                    self.assertIn(rw_wf["review_gate_directive"], captured_prompts[5])

                    # 5. Launch /codex-profile skill with both 2 template options
                    with mock.patch(
                        "codex_mcp.client.create_conversation_with_prompt",
                        return_value={"launched": True, "conversation_id": "conv-prof-99", "prompt": "", "fallback_reason": None},
                    ) as mock_launch:
                        launch_res = run_server.handle_message(
                            client,
                            {
                                "jsonrpc": "2.0",
                                "id": "prof-launch",
                                "method": "tools/call",
                                "params": {
                                    "name": "agy-codex-app-launch-skill",
                                    "arguments": {
                                        "name": "量化回测",
                                        "source_text": "回测脚本严防未来函数",
                                        "template_mode": "template_edit",
                                        "base_profile_id": "data_ai_automation",
                                    },
                                },
                            },
                        )
                        self.assertFalse(launch_res.get("isError"))
                        called = mock_launch.call_args.args[0]
                        self.assertIn("/codex-profile", called)
                        self.assertIn("方式 1", called)
                        self.assertIn("data_ai_automation", called)
                        self.assertIn("量化回测", called)

                        client.launch_profile_skill(template_mode="distill_custom", name="移动端排错")
                        self.assertIn("方式 2", mock_launch.call_args.args[0])

                    # 6. Deleting active custom profile resets default_profile back to auto
                    del_res = run_server.handle_message(
                        client,
                        {
                            "jsonrpc": "2.0",
                            "id": "prof-del",
                            "method": "tools/call",
                            "params": {
                                "name": "agy-codex-profiles",
                                "arguments": {
                                    "action": "delete",
                                    "profile_id": "frontend_polish",
                                    "session_key": "conv-prof-1",
                                },
                            },
                        },
                    )
                    self.assertFalse(del_res.get("isError"))
                    self.assertEqual(client.get_prefs(session_key="conv-prof-1")["default_profile"], "auto")

                    # 7. research_writing route_task preserves non-Codex engine next_steps rewriting
                    client.set_prefs({"codex_enabled": True, "execution_engine": "pi"}, session_key="conv-rw-pi")
                    route_rw = client.route_task(
                        task_summary="按工程书执行 CVPR 论文消融实验并做数据合规性审稿",
                        target_paths=["paper/main.tex"],
                        estimated_files=3,
                        estimated_lines=150,
                        risk_level="medium",
                        session_key="conv-rw-pi",
                    )
                    self.assertEqual(route_rw["profile"]["id"], "research_writing")
                    self.assertEqual(route_rw["agy_recommendation"]["raw"], "Gemini Carbon (High)")
                    steps_joined = "\n".join(route_rw["next_steps"])
                    self.assertIn("Pi Agent via codex-ask(", steps_joined)
                    self.assertIn("Pi Agent [", steps_joined)
                    self.assertIn("Pi Agent via codex-review(", steps_joined)
                    self.assertIn("Gemini Carbon (High)", steps_joined)

                    # 8. default_profile='none' disables domain matching and supports overrides & non-git fallback
                    act_none = run_server.handle_message(
                        client,
                        {
                            "jsonrpc": "2.0",
                            "id": "prof-none",
                            "method": "tools/call",
                            "params": {
                                "name": "agy-codex-profiles",
                                "arguments": {
                                    "action": "activate",
                                    "profile_id": "none",
                                    "scope": "session",
                                    "enable_codex": True,
                                    "session_key": "conv-none-1",
                                },
                            },
                        },
                    )
                    self.assertFalse(act_none.get("isError"))
                    self.assertEqual(act_none["structuredContent"]["default_profile"], "none")
                    self.assertIsNone(act_none["structuredContent"]["profile"])

                    route_none = client.route_task(
                        task_summary="Write CVPR paper rebuttal and audit OAuth XSS vulnerability",
                        target_paths=["paper/main.tex", "auth_security.py"],
                        estimated_files=4,
                        estimated_lines=220,
                        session_key="conv-none-1",
                        cwd=tmp,
                    )
                    self.assertEqual(route_none["profile"]["id"], "none")
                    self.assertEqual(route_none["profile_match"]["source"], "profile_disabled")
                    self.assertEqual(route_none["profile"]["verification_mode"], "artifact_rubric")
                    self.assertEqual(route_none["collaboration_pattern"], "spec_split_parallel")
                    self.assertEqual(route_none["agy_recommendation"]["raw"], "Gemini Neon (High)")

                    # User can still customize stage models under profile_model_overrides['none']
                    client.set_prefs(
                        {"profile_model_overrides": {"none": {"review_codex_effort": "medium"}}},
                        session_key="conv-none-1",
                    )
                    prefs_none = client.get_prefs(session_key="conv-none-1")
                    _, none_rev_eff = client._resolve_execution_options(
                        None, None, stage="review", prefs=prefs_none, profile_id=None
                    )
                    self.assertEqual(none_rev_eff, "medium")

                    # Actual review() with omitted profile_id honors default_profile='none' in prompt, result, and telemetry
                    none_rev_prompts: list[str] = []

                    def fake_none_review(*, prompt, **kwargs):
                        none_rev_prompts.append(prompt)
                        return {
                            "thread_id": "th-none-rev",
                            "turn_id": "turn-none-rev",
                            "text": '```json\n{"verdict":"pass","summary":"ok","blockers":[],"suggestions":[],"blocker_categories":[],"missing_evidence":[]}\n```',
                            "model": kwargs.get("model") or "gpt-6.3-astra",
                            "reasoning_effort": kwargs.get("reasoning_effort") or "medium",
                            "usage": {},
                        }

                    with mock.patch.object(client, "_execute_turn", side_effect=fake_none_review):
                        none_rev = client.review(
                            cwd=tmp,
                            acceptance_criteria="Neutral universal review",
                            review_mode="artifact_rubric",
                            session_key="conv-none-1",
                        )
                    self.assertEqual(none_rev["profile_id"], "none")
                    self.assertIn("领域画像：`none`", none_rev_prompts[0])
                    latest_rec = client.telemetry.read_recent_records(limit=10)[-1]
                    self.assertEqual(latest_rec.get("profile_id"), "none")

                    # Reserved 'none' ID cannot be overwritten or deleted, and failed delete preserves prefs/overrides
                    with self.assertRaises(ValueError):
                        ProfileStore(Path(tmp) / "p").save_profile({"id": "none", "name": "Fake None"})
                    del_none = run_server.handle_message(
                        client,
                        {
                            "jsonrpc": "2.0",
                            "id": "prof-del-none",
                            "method": "tools/call",
                            "params": {
                                "name": "agy-codex-profiles",
                                "arguments": {
                                    "action": "delete",
                                    "profile_id": "none",
                                    "session_key": "conv-none-1",
                                },
                            },
                        },
                    )
                    self.assertTrue(del_none.get("isError"))
                    preserved_none = client.get_prefs(session_key="conv-none-1")
                    self.assertEqual(preserved_none["default_profile"], "none")
                    self.assertEqual(
                        preserved_none["profile_model_overrides"].get("none"),
                        {"review_codex_effort": "medium"},
                    )
                finally:
                    client.shutdown()


if __name__ == "__main__":
    unittest.main()
