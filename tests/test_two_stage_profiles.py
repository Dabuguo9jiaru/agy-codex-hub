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

        # Research writing keeps AGY as primary writer to avoid bloated prose
        rw = BUILTIN_PROFILE_MAP["research_writing"]["two_stage_workflow"]
        self.assertEqual(rw["delivery"]["execute_owner"], "antigravity")
        self.assertEqual(rw["delivery"]["review_codex_effort"], "xhigh")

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
                    self.assertIn(DEFAULT_ANTI_BLOAT_DIRECTIVE, captured_prompts[0])
                    self.assertIn(DEFAULT_REVIEW_GATE_DIRECTIVE, captured_prompts[1])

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
                finally:
                    client.shutdown()


if __name__ == "__main__":
    unittest.main()
