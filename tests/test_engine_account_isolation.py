import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from codex_mcp.client import CodexAppServerClient
from codex_mcp.engines.bindings import resolve_stage_binding
from codex_mcp.prefs import write_prefs


class TestAccountIsolation(unittest.TestCase):
    def setUp(self):
        self.cwd = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, CODEX_TELEMETRY_FILE=str(Path(self.cwd) / "telemetry.jsonl")))
        self.client = c = CodexAppServerClient()
        self.addCleanup(c.shutdown)
        self.config = dict(
            id="local", name="Local", executable=sys.executable, supports_readonly=True, model_flag="-m",
            output_format="json", resume_flag="-r", args=["-c",
                "import json,sys;sys.stdin.read();print(json.dumps(dict(text=str(sys.argv[1:]),session_id='abc')))"],
        )
        c.custom_engine_store.save(self.config)
        c.set_prefs({"execution_engine": "local", "codex_enabled": True, "block_high_cost_models": True})
        c._global_runtime().quota_guard_state = {"paused": True, "remaining_percent": 0, "reason": "quota_exhausted"}
        write_prefs(c._prefs_path, {"codex_accounts": [
            dict(id="deleted", label="Temp", enabled=True, codex_home=self.cwd, priority=1),
        ]})
        write_prefs(c._prefs_path, {"codex_account_id": "deleted"}, session_key="chat")
        write_prefs(c._prefs_path, {"codex_accounts": []})
        self.assertEqual(c.get_account_binding("chat")["status"], "missing")

    def test_mixed_stage_route_and_admission(self):
        c = self.client
        stages = dict(plan=dict(engine_id="claude-code", model="opus", reasoning_effort="max"),
                      execute=dict(engine_id="codex", model="gpt-mine", reasoning_effort="high"),
                      review=dict(engine_id="opencode", model="org/reviewer", reasoning_effort="low"))
        c.set_prefs({"stage_bindings": stages, "collaboration_intensity": "strict"}, session_key="chat")
        with patch.object(c, "get_cached_rate_limits", return_value=None) as quota:
            route = c.route_task(task_summary="Refactor backend API and add tests", cwd=self.cwd,
                                 estimated_files=6, estimated_lines=300, session_key="chat")
            quota.assert_called_once_with(session_key="chat")
        self.assertEqual(route["execution_engine"], "codex")
        for name, field in (("plan", "design"), ("execute", "develop"), ("review", "verify")):
            policy = "codex_pool" if name == "execute" else "independent"
            self.assertEqual(route["stage_bindings"][name], dict(stages[name], account_policy=policy))
            self.assertEqual(route["three_stage_plan"][field]["codex_model"], stages[name]["model"])
            self.assertEqual(route["three_stage_plan"][field]["engine_id"], stages[name]["engine_id"])
        for wf in (route["two_stage_plan"], route["profile"]["two_stage_workflow"]):
            self.assertEqual(wf["design"]["codex_model"], "opus")
            self.assertEqual(wf["delivery"]["codex_model"], "gpt-mine")
            self.assertEqual(wf["delivery"]["review_codex_model"], "org/reviewer")
        for step in route["next_steps"]:
            if step.startswith("Stage 1 (Audit)") or step.startswith("Stage 3"):
                self.assertNotIn("gpt-", step)
        self.assertIn("org/reviewer", " ".join(route["next_steps"]))
        with patch.object(c, "_resolve_session_account", side_effect=AssertionError("account")), \
             patch.object(c, "_ensure_codex_enabled", side_effect=AssertionError("quota")), \
             patch.object(c, "_rotate_after_drain") as rotate, \
             patch.object(c, "_execute_turn", return_value={"text": "ok"}) as turn:
            for tool, runner, stage in (
                ("codex_ask", lambda: c.ask(prompt="plan", cwd=self.cwd, session_key="chat"), "plan"),
                ("codex_review", lambda: c.review(cwd=self.cwd, session_key="chat", acceptance_criteria="ok",
                                                  review_mode="artifact_rubric", artifact_text="x"), "review"),
            ):
                c.run_with_handoff(tool, runner, metadata={"session_key": "chat"}, handoff_sec=0)
                self.assertEqual(turn.call_args.kwargs["engine"], stages[stage]["engine_id"])
                self.assertEqual(turn.call_args.kwargs["model"], stages[stage]["model"])
                self.assertEqual(turn.call_args.kwargs["stage_binding"].account_policy, "independent")
            rotate.assert_not_called()
        with patch.object(c, "_ensure_codex_enabled", side_effect=RuntimeError("pool guard")) as guard:
            with self.assertRaisesRegex(RuntimeError, "pool guard"):
                c.run_task(prompt="execute", cwd=self.cwd, session_key="chat")
            self.assertEqual(guard.call_args.args[0]["execution_engine"], "codex")

    def test_handoff_freezes_custom_revision_before_worker(self):
        c = self.client
        c.set_prefs({"execution_engine": "codex", "stage_bindings": {
            "plan": {"engine_id": "local", "model": "frozen"}}}, session_key="chat")
        original = c.custom_engine_store.get("local")

        def worker():
            job = c._current_job()
            self.assertEqual((job["engine"], job["account_policy"], job["model"]), ("local", "independent", "frozen"))
            self.assertEqual(job.stage_binding.engine_revision, original["revision"])
            c.set_prefs({"stage_bindings": {}}, session_key="chat")
            c.custom_engine_store.save(dict(original, model_flag="--changed"))
            return c.ask(prompt="plan", cwd=self.cwd, session_key="chat")

        with patch.object(c, "_resolve_session_account", side_effect=AssertionError("account")):
            result = c.run_with_handoff("codex_ask", worker, metadata={"session_key": "chat"}, handoff_sec=0)
        self.assertEqual(result["text"], "['-m', 'frozen']")
        self.assertEqual(c.external_thread_store.get(result["thread_id"])["engine_revision"], original["revision"])

    def test_binding_priority_capability_and_manual(self):
        c = self.client
        prefs = c.set_prefs(dict(mode="manual", manual_model="manual", stage_bindings={
            "plan": dict(engine_id="local", model="locked"),
            "execute": dict(engine_id="pi", model="override", reasoning_effort="max"),
            "review": dict(engine_id="codex")}))
        resolve = c.engine_registry
        self.assertEqual(resolve_stage_binding(resolve, prefs, "plan", explicit_model="caller").model, "caller")
        self.assertIsNone(resolve_stage_binding(resolve, prefs, "plan", explicit_engine="opencode").model)
        self.assertEqual(resolve_stage_binding(resolve, prefs, "review").model, "manual")
        binding = resolve_stage_binding(resolve, prefs, "execute")
        self.assertEqual((binding.model, binding.reasoning_effort), ("override", "max"))
        c.custom_engine_store.save(dict(self.config, model_flag="", supports_readonly=False))
        with self.assertRaisesRegex(ValueError, "missing model_flag"):
            resolve_stage_binding(resolve, prefs, "plan")
        with self.assertRaisesRegex(ValueError, "read-only"):
            resolve_stage_binding(resolve, prefs, "plan", sandbox="read-only")

    def test_handoff_model_and_worker_isolation(self):
        c = self.client
        with patch.object(c, "_resolve_session_account", side_effect=AssertionError("account lookup")), \
             patch.object(c, "_ensure_codex_enabled", side_effect=AssertionError("quota")), \
             patch.object(c, "_runtime_for", side_effect=AssertionError("runtime")), \
             patch.object(c, "_rotate_after_drain") as rotate, \
             patch.object(c, "_maybe_proactive_rotate_earliest_reset") as proactive:
            result = c.run_with_handoff("codex_ask", lambda: c.ask(prompt="test", cwd=self.cwd, session_key="chat"),
                                        metadata={"session_key":"chat"}, handoff_sec=0)
            self.assertIsNone(result["account_id"])
            self.assertEqual(result["text"], "[]")
            started = c.start_task(prompt="test", cwd=self.cwd, sandbox="read-only", session_key="chat",
                                   model="own", thread_id=result["thread_id"])
            snap = c.task_status(started["job_id"], wait_sec=10)
            self.assertEqual(snap["status"], "completed", snap)
            self.assertEqual(snap["account_policy"], "independent")
            self.assertEqual(snap["result"]["text"], "['-m', 'own', '-r', 'abc']")
            rotate.assert_not_called()
            proactive.assert_not_called()

    def test_all_independent_engines_bypass_pool_and_withdrawal(self):
        c = self.client
        for eid in ("claude-code", "gemini-cli", "opencode", "local"):
            with self.subTest(engine=eid), patch.object(c, "_ensure_codex_enabled") as quota, \
                 patch.object(c, "_resolve_session_account") as account, \
                 patch.object(c, "_execute_turn", return_value={"text":"ok"}) as turn:
                c.ask(prompt="test", cwd=self.cwd, session_key="chat", _execution_engine=eid)
                self.assertIsNone(turn.call_args.kwargs["model"])
                quota.assert_not_called()
                account.assert_not_called()
                job = c.job_manager.create_job("codex_run_task", engine=eid, account_policy=c._engine_account_policy(eid))
                c.job_manager.withdraw_queued("5h 0%", resets_at=None, resets_at_iso=None)
                self.assertFalse(c.job_manager.withdraw_unclaimed(job.job_id, "5h 0%"))
                self.assertEqual(job["status"], "running")
                c.job_manager.complete(job, {})
        with patch.object(c, "_ensure_codex_enabled", side_effect=RuntimeError("native quota")):
            with self.assertRaisesRegex(RuntimeError, "native quota"):
                c.generate_image(prompt="art", cwd=self.cwd)

    def test_review_uses_independent_model_and_read_only(self):
        c = self.client
        c.set_prefs({"mode": "manual", "manual_model": "gpt-6.3-astra"})
        result = c.review(cwd=self.cwd, session_key="chat", acceptance_criteria="read the sample",
                          review_mode="artifact_rubric", artifact_text="sample")
        self.assertEqual(result["text"], "[]")
        self.assertEqual(result["engine"], "local")
        self.assertEqual(result["sandbox"], "read-only")
        self.assertIsNone(result["model"])

    def test_wave_bypasses_pinned_account_and_quota(self):
        c = self.client
        c.set_prefs({"execution_engine": "codex", "stage_bindings": {
            "execute": {"engine_id": "local", "model": "wave-model"}}}, session_key="chat")
        dispatch = c.wave_manager.dispatch_wave

        def change_before_start(**kwargs):
            c.set_prefs({"stage_bindings": {}}, session_key="chat")
            c.custom_engine_store.save(dict(self.config, model_flag="--changed"))
            return dispatch(**kwargs)

        with patch.object(c, "_ensure_codex_enabled", side_effect=AssertionError("quota")), \
             patch.object(c, "_resolve_session_account", side_effect=AssertionError("account")), \
             patch.object(c.wave_manager, "dispatch_wave", side_effect=change_before_start):
            wave = c.dispatch_wave(cwd=self.cwd, contract_lock="fixed", session_key="chat",
                                   subtasks=[dict(id="one", title="test", prompt="check", sandbox="read-only")])
            self.assertEqual(wave["account_policy"], "independent")
            result = c.wave_status(wave_id=wave["wave_id"], wait_sec=10)
            self.assertEqual(result["status"], "completed", result)
            self.assertEqual(wave["engine_revision"], 1)
            self.assertEqual(result["subtasks"][0]["model"], "wave-model")
            self.assertEqual(result["subtasks"][0]["summary_preview"], "['-m', 'wave-model']")

    def test_all_stages_independent_skip_router_quota_even_with_codex_default(self):
        c = self.client
        c.set_prefs({"execution_engine": "codex", "stage_bindings": {
            "plan": {"engine_id": "claude-code"}, "execute": {"engine_id": "local"},
            "review": {"engine_id": "opencode"}}})
        with patch.object(c, "get_cached_rate_limits", side_effect=AssertionError("quota")):
            route = c.route_task(task_summary="Refactor API", cwd=self.cwd, estimated_files=5)
        self.assertEqual(route["account_policy"], "independent")
        self.assertNotIn("gpt-", " ".join(route["next_steps"]))

    def test_thread_scope_and_cleanup(self):
        c = self.client
        tid = c.ask(prompt="test", cwd=self.cwd, session_key="chat")["thread_id"]
        for engine in ("codex", "pi"):
            with self.assertRaisesRegex(ValueError, "External thread"):
                c._validate_engine_thread_id(engine, tid)
        for thread in ("pi_0123456789abcdef", "codex", "ext_invalid"):
            with self.assertRaises(ValueError):
                c._validate_engine_thread_id("local", thread)
        with self.assertRaisesRegex(ValueError, "SCOPE"):
            c.ask(prompt="test", thread_id=tid, session_key="chat", _execution_engine="opencode")
        self.assertEqual(c.manage_threads("list", session_key="chat")["threads"][0]["engine"], "local")
        self.assertEqual(c.manage_threads("list", account_id="default")["count"], 0)
        with self.assertRaisesRegex(ValueError, "SCOPE"):
            c.manage_threads("close", tid, session_key="wrong")
        self.assertTrue(c.manage_threads("close", tid, session_key="chat")["closed"])
        c.ask(prompt="test", cwd=self.cwd, session_key="chat")
        self.assertEqual(c.manage_threads("reset", session_key="chat")["cleared_threads"], 1)

    def test_cancel_active_job(self):
        c = self.client
        c.custom_engine_store.save({**self.config, "args":["-c", "import time;time.sleep(30)"]})
        started = c.start_task(prompt="test", cwd=self.cwd, sandbox="read-only", session_key="chat")
        jid = started["job_id"]
        deadline = time.monotonic()+5
        while not c.task_status(jid).get("turn_id") and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(c.task_status(jid)["turn_started"])
        c.cancel_task(jid)
        self.assertEqual(c.task_status(jid, wait_sec=5)["status"], "cancelled")
        self.assertFalse(c._external_active_turns)

    def test_independent_agy_disposition_route_and_cross_model(self):
        c = self.client
        c.set_prefs({"codex_enabled": True, "execution_engine": "claude-code"}, session_key="chat_ext")
        c.agy_quota_provider = lambda: {"status": "low_no_standby", "geminiFiveHourPct": 8}
        with patch.object(c, "evaluate_quota_guard", side_effect=AssertionError("must not touch codex guard")):
            disp = c.agy_quota_disposition("chat_ext")
            self.assertIsNotNone(disp)
        routed = c.route_task(
            task_summary="Refactor multi-module backend API and add unit tests",
            cwd=self.cwd,
            session_key="chat_ext",
            estimated_files=4,
            estimated_lines=160,
        )
        self.assertEqual(routed["execution_engine"], "claude-code")
        self.assertEqual(routed["account_policy"], "independent")
        self.assertIsNone(routed["primary_model"])
        for step in routed.get("next_steps", []):
            self.assertNotIn("gpt-6.", step)
        for stg in ("design", "develop", "verify"):
            self.assertEqual(routed["three_stage_plan"][stg]["codex_model"], "")
        self.assertEqual(routed["two_stage_plan"]["design"]["codex_model"], "")
        self.assertEqual(routed["two_stage_plan"]["delivery"]["codex_model"], "")
        self.assertEqual(routed["two_stage_plan"]["delivery"]["review_codex_model"], "")

        # Cross-model verification uses actual reviewer engine/model vs producer_model
        with patch.object(c, "_execute_turn", return_value={
            "status": "completed", "engine": "claude-code", "model": "claude-sonnet-4",
            "reasoning_effort": "high", "sandbox": "read-only", "cwd": self.cwd,
            "duration_ms": 10, "text": '{"verdict":"pass","summary":"ok","blockers":[],"suggestions":[]}',
        }):
            same_res = c.review(
                cwd=self.cwd, session_key="chat_ext", acceptance_criteria="ok",
                review_mode="artifact_rubric", artifact_text="x", producer_model="claude-sonnet-4",
            )
            self.assertFalse(same_res["cross_model_verified"])
            diff_res = c.review(
                cwd=self.cwd, session_key="chat_ext", acceptance_criteria="ok",
                review_mode="artifact_rubric", artifact_text="x", producer_model="codex",
            )
            self.assertTrue(diff_res["cross_model_verified"])
            same_vendor_diff_res = c.review(
                cwd=self.cwd, session_key="chat_ext", acceptance_criteria="ok",
                review_mode="artifact_rubric", artifact_text="x", producer_model="claude-opus-4",
            )
            self.assertTrue(same_vendor_diff_res["cross_model_verified"])
        with patch.object(c, "_execute_turn", return_value={
            "status": "completed", "engine": "opencode", "model": None,
            "reasoning_effort": None, "sandbox": "read-only", "cwd": self.cwd,
            "duration_ms": 10, "text": '{"verdict":"pass","summary":"ok","blockers":[],"suggestions":[]}',
        }):
            unknown_res = c.review(
                cwd=self.cwd, session_key="chat_ext", acceptance_criteria="ok",
                review_mode="artifact_rubric", artifact_text="x", producer_model="gpt-6.2-sol",
                _execution_engine="opencode",
            )
            self.assertFalse(unknown_res["cross_model_verified"])

        # Independent engines still honor master codex_enabled=False switch, and are not blocked by Codex quota unavailability
        c.set_prefs({"codex_enabled": False, "execution_engine": "claude-code"}, session_key="chat_off")
        self.assertFalse(c.is_codex_quota_known_unavailable(c.get_prefs(session_key="chat_off")))
        with self.assertRaisesRegex(RuntimeError, "CODEX_DISABLED"):
            c.ask(prompt="test", cwd=self.cwd, session_key="chat_off")
        with self.assertRaisesRegex(RuntimeError, "CODEX_DISABLED"):
            c.run_task(prompt="test", cwd=self.cwd, session_key="chat_off")
        with self.assertRaisesRegex(RuntimeError, "CODEX_DISABLED"):
            c.start_task(prompt="test", cwd=self.cwd, session_key="chat_off")
        with self.assertRaisesRegex(RuntimeError, "CODEX_DISABLED"):
            c.review(cwd=self.cwd, session_key="chat_off", acceptance_criteria="ok", review_mode="artifact_rubric", artifact_text="x")
        with self.assertRaisesRegex(RuntimeError, "CODEX_DISABLED"):
            c.dispatch_wave(cwd=self.cwd, contract_lock="x", session_key="chat_off",
                            subtasks=[dict(id="s1", title="t", prompt="p", sandbox="read-only")])

        # Default codex + all 3 stages bound to independent CLIs -> NOT quota unavailable even if Codex quota exhausted
        c.set_prefs({
            "codex_enabled": True,
            "execution_engine": "codex",
            "stage_bindings": {
                "plan": {"engine_id": "claude-code", "model": "opus"},
                "execute": {"engine_id": "opencode"},
                "review": {"engine_id": "gemini-cli"},
            },
        }, session_key="chat_all_ext_stages")
        self.assertFalse(c.is_codex_quota_known_unavailable(c.get_prefs(session_key="chat_all_ext_stages")))
        # Mixed session (independent plan/review + codex execute) also must not disable entire session
        c.set_prefs({
            "codex_enabled": True,
            "execution_engine": "codex",
            "stage_bindings": {
                "plan": {"engine_id": "claude-code", "model": "opus"},
            },
        }, session_key="chat_mixed_stages")
        self.assertFalse(c.is_codex_quota_known_unavailable(c.get_prefs(session_key="chat_mixed_stages")))

        # Global default claude-code + plan model=opus (without engine_id):
        # switching session default to gemini-cli (or global engine_select) MUST NOT inherit opus onto gemini-cli
        c.set_prefs({
            "codex_enabled": True,
            "execution_engine": "claude-code",
            "stage_bindings": {"plan": {"model": "opus"}},
        })
        c.set_prefs({"execution_engine": "gemini-cli"}, session_key="chat_switch_def")
        eff_sw = c.get_prefs(session_key="chat_switch_def")
        self.assertNotIn("plan", eff_sw.get("stage_bindings", {}))
        c.manage_pi_agent(action="engine_select", engine_id="gemini-cli")
        eff_global_sw = c.get_prefs()
        self.assertNotIn("plan", eff_global_sw.get("stage_bindings", {}))

        # Route with backslash in custom engine name & default_model must not trigger re.error
        c.custom_engine_store.save({**self.config, "id": "custom_bs", "name": r"Local\Model", "default_model": r"org\m1"})
        c.set_prefs({"codex_enabled": True, "execution_engine": "custom_bs"}, session_key="chat_bs")
        bs_routed = c.route_task(task_summary="Refactor API", cwd=self.cwd, session_key="chat_bs", estimated_files=4, estimated_lines=120)
        self.assertEqual(bs_routed["primary_model"], r"org\m1")
