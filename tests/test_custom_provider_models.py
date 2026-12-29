"""Tests for Codex & Pi Agent custom API provider/model discovery, store, routing, and execution isolation."""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest import mock

from codex_mcp.client import CodexAppServerClient, QuotaBlockedError
from codex_mcp.engines.bindings import resolve_stage_binding
from codex_mcp.engines.providers import (
    CUSTOM_CODEX_RUNTIME_ID,
    custom_codex_runtime_id,
    discover_codex_custom_providers,
    discover_pi_custom_providers,
    is_custom_provider_model,
    normalize_custom_provider_model,
    parse_pi_list_models_output,
    sanitize_provider_base_url,
    split_provider_model,
)
from codex_mcp.engines.registry import EngineRegistry
from codex_mcp.engines.store import CustomEngineStore


class TestCustomProviderHelpersAndDiscovery(unittest.TestCase):
    def test_provider_model_parsing_and_pool_exclusion(self):
        self.assertEqual(split_provider_model("gpt-6.3-astra"), (None, "gpt-6.3-astra"))
        self.assertFalse(is_custom_provider_model("gpt-6.3-astra"))
        self.assertFalse(is_custom_provider_model("openai/gpt-6.3-astra"))
        self.assertFalse(is_custom_provider_model("OPENAI-CODEX/gpt-6.3-astra"))
        self.assertIsNone(normalize_custom_provider_model("OPENAI/gpt-5"))
        self.assertIsNone(normalize_custom_provider_model("/missing-provider"))
        self.assertIsNone(normalize_custom_provider_model("custom/"))
        self.assertIsNone(normalize_custom_provider_model("custom/has space"))

        self.assertEqual(split_provider_model("custom/deepseek-reasoner"), ("custom", "deepseek-reasoner"))
        self.assertTrue(is_custom_provider_model("custom/deepseek-reasoner"))
        self.assertEqual(
            split_provider_model("openrouter/google/gemini-2.5-pro"),
            ("openrouter", "google/gemini-2.5-pro"),
        )
        self.assertEqual(
            normalize_custom_provider_model("  openrouter/google/gemini-2.5-pro  "),
            "openrouter/google/gemini-2.5-pro",
        )

    def test_codex_config_toml_discovery_redacts_secrets_and_reads_profiles(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "catalog.json").write_text(
                json.dumps({"models": [{"slug": "deepseek-chat"}, {"id": "qwen-coder"}]}),
                encoding="utf-8",
            )
            (root / "config.toml").write_text(
                """
model = "deepseek-reasoner"
model_provider = "custom"
model_catalog_json = "catalog.json"

[model_providers.custom]
name = "Custom Proxy"
base_url = "http://127.0.0.1:3425/v1"
wire_api = "responses"
experimental_bearer_token = "sk-super-secret-do-not-expose"
env_key = "CUSTOM_PROXY_KEY"

[model_providers.openai]
name = "Official OpenAI"
base_url = "https://api.openai.com/v1"

[profiles.claude_work]
model_provider = "magpie"
model = "claude-sonnet-4-6"
""",
                encoding="utf-8",
            )
            discovered = discover_codex_custom_providers(root)
            prov_ids = [p["id"] for p in discovered["providers"]]
            self.assertEqual(prov_ids, ["custom"])
            self.assertNotIn("sk-super-secret-do-not-expose", json.dumps(discovered))
            self.assertEqual(discovered["providers"][0]["env_key"], "CUSTOM_PROXY_KEY")
            self.assertEqual(
                discovered["models"],
                [
                    "custom/deepseek-reasoner",
                    "custom/deepseek-chat",
                    "custom/qwen-coder",
                    "magpie/claude-sonnet-4-6",
                ],
            )

    def test_pi_custom_discovery_and_list_models_parser(self):
        with TemporaryDirectory() as tmp:
            agent_dir = Path(tmp)
            (agent_dir / "models.json").write_text(
                json.dumps({
                    "providers": {
                        "ollama": {
                            "baseUrl": "http://localhost:11434/v1",
                            "api": "openai-completions",
                            "apiKey": "secret-ollama-token",
                            "models": [{"id": "qwen2.5-coder:7b"}],
                        },
                        "openai-codex": {"models": [{"id": "gpt-6.3-astra"}]},
                    }
                }),
                encoding="utf-8",
            )
            (agent_dir / "auth.json").write_text(
                json.dumps({"anthropic": {"type": "api_key", "key": "sk-ant-secret"}, "openai-codex": {"type": "oauth"}}),
                encoding="utf-8",
            )
            (agent_dir / "settings.json").write_text(
                json.dumps({"defaultProvider": "anthropic", "defaultModel": "claude-sonnet-4-6"}),
                encoding="utf-8",
            )
            discovered = discover_pi_custom_providers(agent_dir)
            self.assertEqual({p["id"] for p in discovered["providers"]}, {"ollama", "anthropic"})
            self.assertNotIn("sk-ant-secret", json.dumps(discovered))
            self.assertEqual(discovered["models"], ["ollama/qwen2.5-coder:7b", "anthropic/claude-sonnet-4-6"])

        tabular = """
PROVIDER         MODEL                        CONTEXT
openai-codex     gpt-6.3-astra                200k
anthropic        claude-sonnet-4-6            200k
openrouter/google/gemini-2.5-pro
deepseek         deepseek-reasoner            128k
"""
        self.assertEqual(
            parse_pi_list_models_output(tabular),
            [
                "anthropic/claude-sonnet-4-6",
                "openrouter/google/gemini-2.5-pro",
                "deepseek/deepseek-reasoner",
            ],
        )


class TestDualEngineBindingsStoreAndExecution(unittest.TestCase):
    def test_store_and_dynamic_stage_binding_for_codex_and_pi(self):
        with TemporaryDirectory() as tmp:
            store = CustomEngineStore(Path(tmp) / "engines.json")
            reg = EngineRegistry(store)

            # Save custom provider models for codex and pi; bare or openai/ models are rejected
            res_c = store.save_engine_models("codex", models=["custom/deepseek-reasoner", "magpie/claude-opus-4-6"])
            self.assertEqual(res_c["models"], ["custom/deepseek-reasoner", "magpie/claude-opus-4-6"])
            res_p = store.save_engine_models("pi", models=["anthropic/claude-sonnet-4-6"])
            self.assertEqual(res_p["models"], ["anthropic/claude-sonnet-4-6"])

            with self.assertRaises(ValueError):
                store.save_engine_models("codex", models=["gpt-6.3-astra"])
            with self.assertRaises(ValueError):
                store.save_engine_models("pi", models=["openai/gpt-5"])
            with self.assertRaises(ValueError):
                store.save_engine_models("codex", selected_models=["custom/deepseek-reasoner"])

            # Dynamic binding flips account_policy to independent for custom provider/model only
            prefs = {
                "execution_engine": "pi",
                "mode": "auto",
                "auto_effort_by_stage": {"plan": "medium", "execute": "high", "review": "high"},
                "stage_bindings": {
                    "plan": {"engine_id": "codex", "model": "custom/deepseek-reasoner"},
                    "execute": {"engine_id": "pi", "model": "anthropic/claude-sonnet-4-6"},
                    "review": {"engine_id": "pi", "model": "gpt-6.3-astra"},
                },
            }
            b_plan = resolve_stage_binding(reg, prefs, "plan")
            self.assertEqual((b_plan.engine_id, b_plan.account_policy, b_plan.model_provider, b_plan.model),
                             ("codex", "independent", "custom", "custom/deepseek-reasoner"))

            b_exec = resolve_stage_binding(reg, prefs, "execute")
            self.assertEqual((b_exec.engine_id, b_exec.account_policy, b_exec.model_provider, b_exec.model),
                             ("pi", "independent", "anthropic", "anthropic/claude-sonnet-4-6"))

            b_rev = resolve_stage_binding(reg, prefs, "review")
            self.assertEqual((b_rev.engine_id, b_rev.account_policy, b_rev.model_provider, b_rev.model),
                             ("pi", "codex_pool", None, "gpt-6.3-astra"))

            # OPENAI/ prefix cannot bypass codex_pool
            b_openai = resolve_stage_binding(
                reg, {"execution_engine": "codex", "mode": "auto", "stage_bindings": {}},
                "plan", explicit_model="OPENAI/gpt-5",
            )
            self.assertEqual(b_openai.account_policy, "codex_pool")
            self.assertIsNone(b_openai.model_provider)

    def test_client_codex_and_pi_custom_provider_execution_and_thread_isolation(self):
        with TemporaryDirectory() as tmp:
            telemetry = str(Path(tmp) / "telemetry.jsonl")
            with mock.patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": telemetry, "OPENAI_API_KEY": "sk-oai-test", "DEEPSEEK_API_KEY": "sk-ds-test"}, clear=False):
                client = CodexAppServerClient()
                try:
                    client.set_prefs({"codex_enabled": True}, session_key="conv-cust-1")

                    # 1. Env boundary: _build_env keeps DEEPSEEK_API_KEY but still strips OPENAI_API_KEY unless explicitly named as provider_env_key
                    env_default = client._build_env(allow_custom_provider=True, provider_env_key="DEEPSEEK_API_KEY")
                    self.assertIn("DEEPSEEK_API_KEY", env_default)
                    self.assertNotIn("OPENAI_API_KEY", env_default)
                    env_explicit = client._build_env(allow_custom_provider=True, provider_env_key="OPENAI_API_KEY")
                    self.assertIn("OPENAI_API_KEY", env_explicit)

                    # 2. Codex custom provider turn skips pool quota guard, starts CUSTOM_CODEX_RUNTIME_ID, sends modelProvider
                    captured_start: dict = {}

                    def fake_start_resume(**kwargs):
                        captured_start.update(kwargs)
                        return "th-cust-1", {
                            "thread_id": "th-cust-1",
                            "model": kwargs["model"],
                            "model_provider": kwargs["model_provider"],
                            "sandbox": kwargs["sandbox"],
                            "cwd": kwargs["cwd"],
                        }

                    def fake_run_turn(tid, meta, prompt, cwd, sandbox, model, effort, *args, **kwargs):
                        return {
                            "status": "completed",
                            "thread_id": tid,
                            "turn_id": "turn-c1",
                            "model": model,
                            "reasoning_effort": effort,
                            "text": "OK",
                            "usage": {},
                        }

                    with (
                        mock.patch.object(client, "_ensure_task_enabled", side_effect=AssertionError("pool guard must be skipped")),
                        mock.patch.object(client, "_resolve_turn_target", side_effect=AssertionError("pool account target must be skipped")),
                        mock.patch.object(client, "_ensure_runtime_started") as mock_start_rt,
                        mock.patch.object(client, "_start_or_resume_thread", side_effect=fake_start_resume),
                        mock.patch.object(client, "_run_turn", side_effect=fake_run_turn),
                    ):
                        res_codex = client.ask(
                            prompt="ping",
                            cwd=tmp,
                            model="custom/deepseek-reasoner",
                            session_key="conv-cust-1",
                            _execution_engine="codex",
                        )
                    self.assertEqual(res_codex["model"], "custom/deepseek-reasoner")
                    self.assertEqual(res_codex["model_provider"], "custom")
                    self.assertEqual(res_codex["account_policy"], "independent")
                    self.assertEqual(captured_start["model_provider"], "custom")
                    self.assertEqual(captured_start["model"], "deepseek-reasoner")
                    self.assertTrue(mock_start_rt.call_args.kwargs.get("allow_custom_provider"))
                    self.assertEqual(mock_start_rt.call_args.args[0].account_id, custom_codex_runtime_id("custom"))

                    # Cross-domain thread handoff from custom provider to pool account is blocked
                    with self.assertRaisesRegex(ValueError, "THREAD_PROVIDER_MISMATCH"):
                        client._thread_handoff(
                            client.get_prefs(session_key="conv-cust-1"),
                            "codex",
                            "th-cust-1",
                            "default",
                            "follow_global",
                        )

                    # 3. Pi custom provider turn skips pool guard & _resolve_turn_target and passes custom_provider to run_pi_turn
                    captured_pi: dict = {}

                    def fake_run_pi(**kwargs):
                        captured_pi.update(kwargs)
                        return {
                            "status": "completed",
                            "engine": "pi",
                            "account_id": kwargs["account_id"],
                            "thread_id": "pi_aaaaaaaaaaaaaaaaaaaa",
                            "turn_id": "pi_turn_1",
                            "model": f"{kwargs['custom_provider']}/{kwargs['model']}",
                            "model_provider": kwargs["custom_provider"],
                            "reasoning_effort": kwargs["reasoning_effort"] or "high",
                            "text": "OK",
                        }

                    with (
                        mock.patch.object(client, "_ensure_task_enabled", side_effect=AssertionError("pool guard must be skipped")),
                        mock.patch.object(client, "_resolve_turn_target", side_effect=AssertionError("pool account target must be skipped")),
                        mock.patch("codex_mcp.client.run_pi_turn", side_effect=fake_run_pi),
                    ):
                        res_pi = client.ask(
                            prompt="ping",
                            cwd=tmp,
                            model="anthropic/claude-sonnet-4-6",
                            session_key="conv-cust-1",
                            _execution_engine="pi",
                        )
                    self.assertEqual(res_pi["model"], "anthropic/claude-sonnet-4-6")
                    self.assertEqual(res_pi["account_policy"], "independent")
                    self.assertEqual(captured_pi["custom_provider"], "anthropic")
                    self.assertEqual(captured_pi["model"], "claude-sonnet-4-6")
                    self.assertEqual(captured_pi["account_id"], "pi_provider:anthropic")

                    # 4. engine_models(refresh=True) for codex fails open when pool list_models fails (no ChatGPT login)
                    client.engine_registry.store.save_engine_models("codex", models=["custom/my-model"])
                    with (
                        mock.patch.object(client, "list_models", side_effect=RuntimeError("not logged in")),
                        mock.patch.object(client, "discover_codex_provider_models", return_value=["custom/live-model"]),
                    ):
                        eng_res = client.manage_pi_agent(action="engine_models", engine_id="codex", refresh=True)
                    self.assertIn("custom/my-model", eng_res["custom_models"])
                    self.assertIn("custom/live-model", eng_res["custom_models"])
                finally:
                    client.shutdown()

    def test_url_embedded_credentials_sanitized_in_codex_and_pi_discovery(self):
        self.assertEqual(
            sanitize_provider_base_url("https://alice:top-secret-pw@proxy.example.com:8443/v1?api_key=sk-query#frag"),
            "https://proxy.example.com:8443/v1",
        )
        self.assertEqual(sanitize_provider_base_url("ftp://user:pw@example.com/v1"), "")
        self.assertEqual(sanitize_provider_base_url("http://[::1]:3425/v1?token=abc"), "http://[::1]:3425/v1")

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / "codex_home"
            codex_home.mkdir()
            (codex_home / "config.toml").write_text(
                """
[model_providers.custom]
name = "Secret Proxy"
base_url = "https://alice:top-secret-pw@proxy.example.com:8443/v1?api_key=sk-query-secret#frag"
wire_api = "responses"
""",
                encoding="utf-8",
            )
            c_disc = discover_codex_custom_providers(codex_home)
            self.assertEqual(c_disc["providers"][0]["base_url"], "https://proxy.example.com:8443/v1")
            dumped_c = json.dumps(c_disc)
            for secret in ("alice", "top-secret-pw", "sk-query-secret", "frag"):
                self.assertNotIn(secret, dumped_c)

            pi_dir = root / "pi_agent"
            pi_dir.mkdir()
            (pi_dir / "models.json").write_text(
                json.dumps({
                    "providers": {
                        "localproxy": {
                            "baseUrl": "http://piuser:pi-pass@127.0.0.1:11434/v1?token=tok-999#sec",
                            "api": "openai-completions",
                            "models": [{"id": "qwen2.5"}],
                        }
                    }
                }),
                encoding="utf-8",
            )
            p_disc = discover_pi_custom_providers(pi_dir)
            self.assertEqual(p_disc["providers"][0]["base_url"], "http://127.0.0.1:11434/v1")
            dumped_p = json.dumps(p_disc)
            for secret in ("piuser", "pi-pass", "tok-999", "sec"):
                self.assertNotIn(secret, dumped_p)

    def test_process_reuse_env_key_isolation_across_providers_and_discover(self):
        class _FakeProc:
            def __init__(self, env: dict[str, str]):
                self.env = dict(env)
                self.stdin = mock.MagicMock()
                self.stdout = mock.MagicMock()
                self.stderr = mock.MagicMock()
                self._terminated = False

            def poll(self):
                return 0 if self._terminated else None

            def terminate(self):
                self._terminated = True

            def wait(self, timeout=None):
                self._terminated = True
                return 0

            def kill(self):
                self._terminated = True

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / "codex_home"
            codex_home.mkdir()
            (codex_home / "config.toml").write_text(
                """
[model_providers.prov_a]
name = "Prov A"
base_url = "http://127.0.0.1:3425/v1"
env_key = "OPENAI_API_KEY"

[model_providers.prov_b]
name = "Prov B"
base_url = "http://127.0.0.1:3426/v1"
env_key = "DEEPSEEK_API_KEY"
""",
                encoding="utf-8",
            )
            telemetry = str(root / "telemetry.jsonl")
            spawned: list[tuple[str, dict[str, str]]] = []

            with mock.patch.dict(
                os.environ,
                {
                    "CODEX_TELEMETRY_FILE": telemetry,
                    "OPENAI_API_KEY": "sk-oai-secret",
                    "DEEPSEEK_API_KEY": "sk-ds-secret",
                },
                clear=False,
            ):
                os.environ.pop("CODEX_ALLOW_API_KEY", None)
                client = CodexAppServerClient()
                try:
                    def fake_start_once_locked(
                        *,
                        runtime=None,
                        codex_home=None,
                        is_pinned=False,
                        allow_custom_provider=False,
                        provider_env_key=None,
                        **_kw,
                    ):
                        rt = runtime or client._global_runtime()
                        env = client._build_env(
                            codex_home=codex_home,
                            account_id=rt.account_id,
                            is_pinned=is_pinned,
                            allow_custom_provider=allow_custom_provider,
                            provider_env_key=provider_env_key,
                        )
                        proc = _FakeProc(env)
                        rt.proc = proc
                        rt.account = {}
                        rt.started_allow_api_key = bool(allow_custom_provider)
                        rt.started_allow_custom_provider = bool(allow_custom_provider)
                        rt.started_provider_env_key = (
                            (provider_env_key or "").strip().upper() or None if allow_custom_provider else None
                        )
                        spawned.append((rt.account_id, env))

                    def fake_call_request(method, params, timeout_sec=30.0, *, runtime=None):
                        if method == "model/list":
                            return {"data": [{"id": f"{params['modelProvider']}-m1"}]}
                        return {}

                    with (
                        mock.patch("codex_mcp.client._default_codex_home", return_value=codex_home),
                        mock.patch.object(client, "_start_once_locked", side_effect=fake_start_once_locked),
                        mock.patch.object(client, "_call_request", side_effect=fake_call_request),
                    ):
                        # 1. Discover first: starts separate per-provider runtimes with matching env_key
                        disc = client.discover_codex_provider_models(refresh=True)
                        self.assertIn("prov_a/prov_a-m1", disc)
                        self.assertIn("prov_b/prov_b-m1", disc)

                        rt_a = client._runtime_for(custom_codex_runtime_id("prov_a"))
                        rt_b = client._runtime_for(custom_codex_runtime_id("prov_b"))
                        self.assertIsNot(rt_a, rt_b)
                        self.assertIn("OPENAI_API_KEY", rt_a.proc.env)
                        self.assertNotIn("DEEPSEEK_API_KEY", rt_a.proc.env)
                        self.assertNotIn("OPENAI_API_KEY", rt_b.proc.env)
                        self.assertIn("DEEPSEEK_API_KEY", rt_b.proc.env)

                        # 1b. Even with CODEX_ALLOW_API_KEY=1, custom providers never inherit each other's env_key,
                        # and pool runtime does not inherit custom provider non-OpenAI env_key
                        with mock.patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "1"}, clear=False):
                            env_a_allow = client._build_env(
                                codex_home=codex_home, allow_custom_provider=True, provider_env_key="OPENAI_API_KEY",
                            )
                            env_b_allow = client._build_env(
                                codex_home=codex_home, allow_custom_provider=True, provider_env_key="DEEPSEEK_API_KEY",
                            )
                            env_pool_allow = client._build_env(codex_home=codex_home, is_pinned=False)
                        self.assertIn("OPENAI_API_KEY", env_a_allow)
                        self.assertNotIn("DEEPSEEK_API_KEY", env_a_allow)
                        self.assertIn("DEEPSEEK_API_KEY", env_b_allow)
                        self.assertNotIn("OPENAI_API_KEY", env_b_allow)
                        self.assertIn("OPENAI_API_KEY", env_pool_allow)
                        self.assertNotIn("DEEPSEEK_API_KEY", env_pool_allow)

                        # 2. Reusing prov_a then prov_b (and reverse) keeps strict isolation with no leak
                        client.ensure_started(
                            runtime=rt_a, codex_home=codex_home,
                            allow_custom_provider=True, provider_env_key="OPENAI_API_KEY",
                        )
                        client.ensure_started(
                            runtime=rt_b, codex_home=codex_home,
                            allow_custom_provider=True, provider_env_key="DEEPSEEK_API_KEY",
                        )
                        self.assertEqual(len(spawned), 2)
                        self.assertIn("OPENAI_API_KEY", rt_a.proc.env)
                        self.assertNotIn("OPENAI_API_KEY", rt_b.proc.env)

                        # 3. Changing env_key on idle runtime restarts process with new authorization
                        old_proc_a = rt_a.proc
                        client.ensure_started(
                            runtime=rt_a, codex_home=codex_home,
                            allow_custom_provider=True, provider_env_key=None,
                        )
                        self.assertTrue(old_proc_a._terminated)
                        self.assertNotIn("OPENAI_API_KEY", rt_a.proc.env)

                        # 4. Changing env_key while turn is in flight fails fast instead of leaking
                        with rt_a.state_lock:
                            rt_a.in_flight_turns = 1
                        with self.assertRaisesRegex(RuntimeError, "CODEX_CUSTOM_PROVIDER_ENV_CHANGED"):
                            client.ensure_started(
                                runtime=rt_a, codex_home=codex_home,
                                allow_custom_provider=True, provider_env_key="OPENAI_API_KEY",
                            )
                        with rt_a.state_lock:
                            rt_a.in_flight_turns = 0
                finally:
                    client.shutdown()

    def test_custom_codex_thread_resume_and_post_eviction_bidirectional_isolation(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            telemetry = str(root / "telemetry.jsonl")
            with mock.patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": telemetry}, clear=False):
                client = CodexAppServerClient()
                try:
                    client.set_prefs({"codex_enabled": True}, session_key="conv-resume-1")
                    resume_responses: dict[str, dict] = {}

                    def fake_call_request(method, params, timeout_sec=30.0, *, runtime=None):
                        if method == "thread/start":
                            return {
                                "thread": {"id": "th-cust-same", "cwd": tmp},
                                "model": params.get("model"),
                                "modelProvider": params.get("modelProvider"),
                                "sandbox": params.get("sandbox"),
                                "cwd": tmp,
                            }
                        if method == "thread/resume":
                            return resume_responses[params["threadId"]]
                        raise AssertionError(f"Unexpected RPC {method}")

                    def fake_run_turn(tid, meta, prompt, cwd, sandbox, model, effort, *args, **kwargs):
                        return {
                            "status": "completed",
                            "engine": "codex",
                            "account_id": kwargs["runtime"].account_id,
                            "binding_mode": kwargs.get("binding_mode", "custom_provider"),
                            "thread_id": tid,
                            "turn_id": "turn-r1",
                            "model": model,
                            "reasoning_effort": effort,
                            "sandbox": sandbox,
                            "cwd": cwd,
                            "duration_ms": 5,
                            "text": "OK",
                        }

                    with (
                        mock.patch.object(client, "_ensure_task_enabled", side_effect=AssertionError("pool guard must be skipped")),
                        mock.patch.object(client, "_resolve_session_account", side_effect=AssertionError("pool account must not be resolved")),
                        mock.patch.object(client, "_ensure_runtime_started"),
                        mock.patch.object(client, "_call_request", side_effect=fake_call_request),
                        mock.patch.object(client, "_run_turn", side_effect=fake_run_turn),
                    ):
                        # 1. Start custom Codex thread
                        r1 = client.ask(
                            prompt="first",
                            cwd=tmp,
                            model="custom/deepseek-reasoner",
                            session_key="conv-resume-1",
                            _execution_engine="codex",
                        )
                        self.assertEqual(r1["thread_id"], "th-cust-same")

                        # 2. Resume SAME custom Codex provider thread (both cached AND after runtime thread cache cleared)
                        rt_custom = client._runtime_for(custom_codex_runtime_id("custom"))
                        r2 = client.ask(
                            prompt="second cached",
                            cwd=tmp,
                            model="custom/deepseek-reasoner",
                            thread_id="th-cust-same",
                            session_key="conv-resume-1",
                            _execution_engine="codex",
                        )
                        self.assertEqual(r2["thread_id"], "th-cust-same")

                        with rt_custom.state_lock:
                            rt_custom.threads.clear()
                        resume_responses["th-cust-same"] = {
                            "model": "deepseek-reasoner",
                            "modelProvider": "custom",
                            "sandbox": "read-only",
                            "cwd": tmp,
                        }
                        r3 = client.ask(
                            prompt="third after restart",
                            cwd=tmp,
                            model="custom/deepseek-reasoner",
                            thread_id="th-cust-same",
                            session_key="conv-resume-1",
                            _execution_engine="codex",
                        )
                        self.assertEqual(r3["thread_id"], "th-cust-same")

                        # 3. Cross-provider resume MUST fail
                        with self.assertRaisesRegex(ValueError, "THREAD_PROVIDER_MISMATCH"):
                            client.ask(
                                prompt="wrong provider",
                                cwd=tmp,
                                model="magpie/claude-sonnet-4-6",
                                thread_id="th-cust-same",
                                session_key="conv-resume-1",
                                _execution_engine="codex",
                            )

                    # 4. Simulate >500 thread owner index eviction & empty runtime cache -> bidirectional pool isolation
                    with client._state_lock:
                        client._thread_account_index.clear()
                    pool_rt = client._runtime_for("default")
                    with pool_rt.state_lock:
                        pool_rt.threads.clear()
                    with rt_custom.state_lock:
                        rt_custom.threads.clear()

                    resume_responses["th-evicted-custom"] = {
                        "model": "deepseek-reasoner",
                        "modelProvider": "custom",
                        "sandbox": "read-only",
                        "cwd": tmp,
                    }
                    resume_responses["th-evicted-pool-oai"] = {
                        "model": "gpt-6.3-astra",
                        "modelProvider": "openai",
                        "sandbox": "read-only",
                        "cwd": tmp,
                    }
                    resume_responses["th-evicted-pool-none"] = {
                        "model": "gpt-6.3-astra",
                        "modelProvider": None,
                        "sandbox": "read-only",
                        "cwd": tmp,
                    }

                    with (
                        mock.patch.object(client, "_ensure_runtime_started"),
                        mock.patch.object(client, "_call_request", side_effect=fake_call_request),
                    ):
                        # Pool runtime must reject custom-provider thread and NOT record ownership or cache
                        with self.assertRaisesRegex(ValueError, "THREAD_PROVIDER_MISMATCH"):
                            client._resume_thread("th-evicted-custom", "conv-resume-1", runtime=pool_rt)
                        self.assertIsNone(client._get_thread_owner_account("th-evicted-custom"))
                        self.assertNotIn("th-evicted-custom", pool_rt.threads)

                        # Custom runtime must reject pool threads (both explicit 'openai' and None) and NOT record ownership
                        for pool_tid in ("th-evicted-pool-oai", "th-evicted-pool-none"):
                            with self.assertRaisesRegex(ValueError, "THREAD_PROVIDER_MISMATCH"):
                                client._resume_thread(
                                    pool_tid,
                                    "conv-resume-1",
                                    runtime=rt_custom,
                                    model_provider="custom",
                                    allow_custom_provider=True,
                                )
                            self.assertIsNone(client._get_thread_owner_account(pool_tid))
                            self.assertNotIn(pool_tid, rt_custom.threads)
                finally:
                    client.shutdown()

    def test_auto_mode_deferred_custom_model_bypasses_pool_admission(self):
        with TemporaryDirectory() as tmp:
            telemetry = str(Path(tmp) / "telemetry.jsonl")
            with mock.patch.dict(
                os.environ,
                {"CODEX_TELEMETRY_FILE": telemetry, "CODEX_HIGH_COST_MODELS": "gpt-5.4-pro"},
                clear=False,
            ):
                client = CodexAppServerClient()
                try:
                    # 1. auto_primary_model & auto_review_model set to custom/model in auto mode (no stage_bindings)
                    client.set_prefs(
                        {
                            "codex_enabled": True,
                            "mode": "auto",
                            "execution_engine": "codex",
                            "auto_primary_model": "custom/deepseek-reasoner",
                            "auto_review_model": "custom/gpt-5.4-pro",
                            "block_high_cost_models": True,
                            "quota_elasticity": {"enabled": True, "mode": "aggressive"},
                        },
                        session_key="conv-auto-cust",
                    )
                    prefs = client.get_prefs(session_key="conv-auto-cust")
                    with mock.patch.object(
                        client,
                        "get_cached_rate_limits",
                        side_effect=AssertionError("pool rate limits must not be queried for custom models"),
                    ):
                        b_exec = client._stage_binding(prefs, "execute", cwd=tmp)
                        self.assertEqual(b_exec.account_policy, "independent")
                        self.assertEqual(b_exec.model_provider, "custom")
                        self.assertEqual(b_exec.model, "custom/deepseek-reasoner")

                        # High-cost token in custom model name is not blocked by Plus 5h guard,
                        # and quota elasticity does not query Codex pool rate limits
                        b_rev = client._stage_binding(prefs, "review", cwd=tmp)
                        self.assertEqual(b_rev.account_policy, "independent")
                        self.assertEqual(b_rev.model_provider, "custom")
                        self.assertEqual(b_rev.model, "custom/gpt-5.4-pro")

                    # Sanity check: non-custom model with same high-cost token WOULD be blocked
                    with self.assertRaisesRegex(ValueError, "Plus 5h quota guard"):
                        client._guard_auto_model("gpt-5.4-pro", prefs, allow_high_cost_model=False)

                    # 2. profile_model_overrides resolving to custom/model in auto mode
                    client.set_prefs(
                        {
                            "codex_enabled": True,
                            "mode": "auto",
                            "execution_engine": "pi",
                            "auto_primary_model": "gpt-6.3-astra",
                            "default_profile": "software_engineering",
                            "profile_model_overrides": {
                                "software_engineering": {
                                    "execute_codex_model": "anthropic/claude-sonnet-4-6",
                                }
                            },
                        },
                        session_key="conv-auto-prof",
                    )
                    prefs_prof = client.get_prefs(session_key="conv-auto-prof")
                    b_prof = client._stage_binding(prefs_prof, "execute", profile_id="software_engineering", cwd=tmp)
                    self.assertEqual(b_prof.account_policy, "independent")
                    self.assertEqual(b_prof.model_provider, "anthropic")
                    self.assertEqual(b_prof.model, "anthropic/claude-sonnet-4-6")

                    # 3. End-to-end ask() with auto_primary_model=custom/... skips _ensure_task_enabled completely
                    with (
                        mock.patch.object(client, "_ensure_task_enabled", side_effect=AssertionError("pool admission must be bypassed")),
                        mock.patch.object(client, "_execute_turn", return_value={"status": "completed", "thread_id": "t1", "model": "custom/deepseek-reasoner", "text": "OK"}),
                    ):
                        res = client.ask(prompt="hi", cwd=tmp, session_key="conv-auto-cust")
                    self.assertEqual(res["model"], "custom/deepseek-reasoner")
                finally:
                    client.shutdown()

    def test_custom_codex_quota_error_isolated_and_background_job_protected_from_eviction_and_slim_restart(self):
        with TemporaryDirectory() as tmp:
            telemetry = str(Path(tmp) / "telemetry.jsonl")
            with mock.patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": telemetry}, clear=False):
                client = CodexAppServerClient()
                try:
                    client.set_prefs({"slim_codex_runtime": True})
                    client.set_prefs({"codex_enabled": True}, session_key="conv-bg-1")
                    rt = client._runtime_for(custom_codex_runtime_id("custom"))
                    fake_proc = mock.MagicMock()
                    fake_proc.poll.return_value = None
                    rt.proc = fake_proc
                    rt.started_allow_custom_provider = True

                    # 1. Quota error on turn/start must raise plain RuntimeError (NOT QuotaBlockedError) and skip _handle_usage_limit_error
                    with (
                        mock.patch.object(client, "_handle_usage_limit_error", side_effect=AssertionError("pool quota handler must not run")),
                        mock.patch.object(client, "_call_request", side_effect=RuntimeError("Codex turn/start failed: insufficient_quota")),
                    ):
                        with self.assertRaises(RuntimeError) as ctx:
                            client._run_turn(
                                "th-q1", {"cwd": tmp, "sandbox": "read-only"}, "hi", tmp, "read-only",
                                "deepseek-reasoner", "high", 30.0, time.monotonic(), None, None,
                                runtime=rt, binding_mode="custom_provider",
                            )
                        self.assertNotIsInstance(ctx.exception, QuotaBlockedError)
                        self.assertIn("insufficient_quota", str(ctx.exception))

                    # 2. Quota error on turn/completed must also bypass _handle_usage_limit_error
                    def fake_turn_start_fail(method, params, timeout_sec=20.0, *, runtime=None):
                        if method == "turn/start":
                            with runtime.state_lock:
                                q = runtime.thread_queues["th-q2"]
                            q.put({
                                "method": "turn/completed",
                                "params": {"turn": {"id": "turn-q2", "status": "failed", "error": "quota_exceeded"}},
                            })
                            return {"turn": {"id": "turn-q2"}}
                        raise AssertionError(method)

                    with (
                        mock.patch.object(client, "_handle_usage_limit_error", side_effect=AssertionError("pool quota handler must not run")),
                        mock.patch.object(client, "_call_request", side_effect=fake_turn_start_fail),
                    ):
                        with self.assertRaises(RuntimeError) as ctx2:
                            client._run_turn(
                                "th-q2", {"cwd": tmp, "sandbox": "read-only"}, "hi", tmp, "read-only",
                                "deepseek-reasoner", "high", 30.0, time.monotonic(), None, None,
                                runtime=rt, binding_mode="custom_provider",
                            )
                        self.assertNotIsInstance(ctx2.exception, QuotaBlockedError)
                        self.assertIn("quota_exceeded", str(ctx2.exception))

                    # 3. Background start_task custom Codex turn keeps in_flight_turns=1 while streaming
                    turn_started_ev = threading.Event()
                    finish_turn_ev = threading.Event()
                    terminated_while_busy: list[bool] = []
                    orig_terminate = client._terminate_proc_locked

                    def spy_terminate(*args, runtime=None, **kwargs):
                        if runtime is rt:
                            terminated_while_busy.append(rt.is_busy())
                        return orig_terminate(*args, runtime=runtime, **kwargs)

                    def bg_call_request(method, params, timeout_sec=20.0, *, runtime=None):
                        if method == "thread/start":
                            return {
                                "thread": {"id": "th-bg-1", "cwd": tmp},
                                "model": params.get("model"),
                                "modelProvider": params.get("modelProvider"),
                                "sandbox": params.get("sandbox"),
                                "cwd": tmp,
                            }
                        if method == "turn/start":
                            def _deliver():
                                turn_started_ev.set()
                                finish_turn_ev.wait(5.0)
                                with runtime.state_lock:
                                    q = runtime.thread_queues.get("th-bg-1")
                                if q is not None:
                                    q.put({
                                        "method": "item/completed",
                                        "params": {"turnId": "turn-bg-1", "item": {"type": "agentMessage", "phase": "final_answer", "text": "BG_OK"}},
                                    })
                                    q.put({
                                        "method": "turn/completed",
                                        "params": {"turn": {"id": "turn-bg-1", "status": "completed"}},
                                    })

                            threading.Thread(target=_deliver, daemon=True).start()
                            return {"turn": {"id": "turn-bg-1"}}
                        raise AssertionError(method)

                    with (
                        mock.patch.object(client, "_ensure_runtime_started"),
                        mock.patch.object(client, "_call_request", side_effect=bg_call_request),
                        mock.patch.object(client, "_terminate_proc_locked", side_effect=spy_terminate),
                    ):
                        started = client.start_task(
                            prompt="background custom",
                            cwd=tmp,
                            model="custom/deepseek-reasoner",
                            sandbox="read-only",
                            session_key="conv-bg-1",
                            _execution_engine="codex",
                        )
                        self.assertTrue(turn_started_ev.wait(5.0), "background custom turn did not start")
                        # Give worker a moment to enter event_queue.get() (rt.pending is now empty)
                        deadline = time.monotonic() + 2.0
                        while rt.pending and time.monotonic() < deadline:
                            time.sleep(0.01)

                        self.assertEqual(rt.in_flight_turns, 1)
                        self.assertTrue(rt.is_busy())

                        # Toggling slim_codex_runtime must defer restart instead of killing active process
                        client.set_prefs({"slim_codex_runtime": False})
                        self.assertTrue(rt.pending_slim_restart)
                        self.assertIsNotNone(rt.proc)
                        self.assertEqual(terminated_while_busy, [])

                        # Idle eviction must NOT evict busy custom runtime
                        evicted = client.runtime_registry.evict_idle(
                            lambda ev_rt: spy_terminate(runtime=ev_rt),
                            max_running=1,
                            idle_sec=0.0,
                        )
                        self.assertNotIn(rt.account_id, evicted)
                        self.assertIsNotNone(rt.proc)

                        # Let turn finish -> pending slim restart should now execute cleanly after turn release
                        finish_turn_ev.set()
                        status = client.job_manager.wait(started["job_id"], 5.0, until_terminal=True)
                        self.assertEqual(status["status"], "completed")
                        self.assertEqual(status["result"]["text"], "BG_OK")
                        self.assertEqual(rt.in_flight_turns, 0)
                        self.assertFalse(rt.pending_slim_restart)
                        self.assertEqual(terminated_while_busy, [False])
                finally:
                    client.shutdown()

    def test_thread_start_wrong_provider_blocks_owner_recording_and_turn_start(self):
        with TemporaryDirectory() as tmp:
            telemetry = str(Path(tmp) / "telemetry.jsonl")
            with mock.patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": telemetry}, clear=False):
                client = CodexAppServerClient()
                try:
                    client.set_prefs({"codex_enabled": True}, session_key="conv-ts-1")
                    pool_rt = client._runtime_for("default")
                    custom_rt = client._runtime_for(custom_codex_runtime_id("prov_a"))

                    # 1. Pool turn whose thread/start reports a custom modelProvider MUST fail before caching/owner/turn/start
                    with (
                        mock.patch.object(client, "_resolve_turn_target", return_value=(pool_rt, {"mode": "follow_global"}, {"id": "default", "codex_home": ""}, Path(tmp))),
                        mock.patch.object(client, "_ensure_runtime_started"),
                        mock.patch.object(
                            client,
                            "_call_request",
                            return_value={"thread": {"id": "th-leaked-custom", "cwd": tmp}, "modelProvider": "custom", "sandbox": "read-only", "cwd": tmp},
                        ),
                        mock.patch.object(client, "_run_turn", side_effect=AssertionError("turn/start must not run on mismatched provider")),
                    ):
                        with self.assertRaisesRegex(ValueError, "THREAD_PROVIDER_MISMATCH"):
                            client._execute_turn(
                                prompt="secret pool prompt", cwd=tmp, sandbox="read-only",
                                model="gpt-6.3-astra", reasoning_effort="high",
                                session_key="conv-ts-1", stage="plan", engine="codex",
                            )
                    self.assertNotIn("th-leaked-custom", pool_rt.threads)
                    self.assertIsNone(client._get_thread_owner_account("th-leaked-custom"))

                    # 2. Custom provider turn whose thread/start returns another provider or openai MUST fail before caching/owner/turn/start
                    for bad_prov in ("prov_b", "openai", ""):
                        tid = f"th-bad-{bad_prov or 'empty'}"
                        with (
                            mock.patch.object(client, "_ensure_runtime_started"),
                            mock.patch.object(
                                client,
                                "_call_request",
                                return_value={"thread": {"id": tid, "cwd": tmp}, "modelProvider": bad_prov, "sandbox": "read-only", "cwd": tmp},
                            ),
                            mock.patch.object(client, "_run_turn", side_effect=AssertionError("turn/start must not run on mismatched provider")),
                        ):
                            with self.assertRaisesRegex(ValueError, "THREAD_PROVIDER_MISMATCH"):
                                client._execute_turn(
                                    prompt="custom prompt", cwd=tmp, sandbox="read-only",
                                    model="prov_a/model-1", reasoning_effort="high",
                                    session_key="conv-ts-1", stage="plan", engine="codex",
                                )
                        self.assertNotIn(tid, custom_rt.threads)
                        self.assertIsNone(client._get_thread_owner_account(tid))
                finally:
                    client.shutdown()

    def test_wave_subtask_model_override_recomputes_provider_policy_and_in_flight_slot(self):
        with TemporaryDirectory() as tmp:
            telemetry = str(Path(tmp) / "telemetry.jsonl")
            with mock.patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": telemetry}, clear=False):
                client = CodexAppServerClient()
                try:
                    # Case A: Frozen execute model is prov_a/base (independent), subtask overrides to prov_b/other
                    client.set_prefs(
                        {
                            "codex_enabled": True,
                            "mode": "auto",
                            "execution_engine": "codex",
                            "auto_primary_model": "prov_a/base",
                        },
                        session_key="conv-wave-a",
                    )
                    captured_calls_a: list[dict] = []

                    def fake_start_task_a(**kwargs):
                        captured_calls_a.append(kwargs)
                        return {"job_id": "job-wa", "status": "running"}

                    def fake_dispatch_wave_a(*, start_task_fn, subtasks, **_kw):
                        for st in subtasks:
                            start_task_fn(
                                prompt=st["prompt"], cwd=tmp, sandbox="read-only",
                                model=st.get("model"), reasoning_effort=st.get("reasoning_effort"),
                                allowed_paths=st.get("allowed_paths"), forbidden_paths=None,
                                thread_id=None, timeout_sec=60.0, session_key="conv-wave-a",
                            )
                        return {"wave_id": "wave-a", "status": "running", "subtasks": []}

                    with (
                        mock.patch.object(client, "start_task", side_effect=fake_start_task_a),
                        mock.patch.object(client.wave_manager, "dispatch_wave", side_effect=fake_dispatch_wave_a),
                    ):
                        client.dispatch_wave(
                            cwd=tmp,
                            contract_lock="lock",
                            subtasks=[{"id": "s1", "prompt": "do s1", "model": "prov_b/other"}],
                            session_key="conv-wave-a",
                        )
                    self.assertEqual(len(captured_calls_a), 1)
                    tb_a = captured_calls_a[0]["_stage_binding"]
                    self.assertEqual(tb_a.model, "prov_b/other")
                    self.assertEqual(tb_a.model_provider, "prov_b")
                    self.assertEqual(tb_a.account_policy, "independent")
                    self.assertNotIn("_account_id", captured_calls_a[0])

                    # Case B: Frozen execute model is Codex pool, subtask overrides to prov_b/other -> flips to independent & drops pool _account_id
                    client.set_prefs(
                        {
                            "codex_enabled": True,
                            "mode": "auto",
                            "execution_engine": "codex",
                            "auto_primary_model": "gpt-6.3-astra",
                        },
                        session_key="conv-wave-b",
                    )
                    captured_calls_b: list[dict] = []

                    def fake_start_task_b(**kwargs):
                        captured_calls_b.append(kwargs)
                        return {"job_id": "job-wb", "status": "running"}

                    def fake_dispatch_wave_b(*, start_task_fn, subtasks, **_kw):
                        for st in subtasks:
                            start_task_fn(
                                prompt=st["prompt"], cwd=tmp, sandbox="read-only",
                                model=st.get("model"), reasoning_effort=st.get("reasoning_effort"),
                                allowed_paths=st.get("allowed_paths"), forbidden_paths=None,
                                thread_id=None, timeout_sec=60.0, session_key="conv-wave-b",
                            )
                        return {"wave_id": "wave-b", "status": "running", "subtasks": []}

                    with (
                        mock.patch.object(client, "_ensure_codex_enabled"),
                        mock.patch.object(client, "_resolve_session_account", return_value=({"mode": "follow_global"}, {"id": "default"}, Path(tmp))),
                        mock.patch.object(client, "start_task", side_effect=fake_start_task_b),
                        mock.patch.object(client.wave_manager, "dispatch_wave", side_effect=fake_dispatch_wave_b),
                    ):
                        client.dispatch_wave(
                            cwd=tmp,
                            contract_lock="lock",
                            subtasks=[{"id": "s2", "prompt": "do s2", "model": "prov_b/other"}],
                            session_key="conv-wave-b",
                        )
                    self.assertEqual(len(captured_calls_b), 1)
                    tb_b = captured_calls_b[0]["_stage_binding"]
                    self.assertEqual(tb_b.model, "prov_b/other")
                    self.assertEqual(tb_b.model_provider, "prov_b")
                    self.assertEqual(tb_b.account_policy, "independent")
                    self.assertNotIn("_account_id", captured_calls_b[0])
                finally:
                    client.shutdown()

    def test_route_task_auto_matched_non_se_profile_with_custom_model_overrides(self):
        with TemporaryDirectory() as tmp:
            telemetry = str(Path(tmp) / "telemetry.jsonl")
            with mock.patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": telemetry}, clear=False):
                client = CodexAppServerClient()
                try:
                    client.set_prefs(
                        {
                            "codex_enabled": True,
                            "mode": "auto",
                            "execution_engine": "codex",
                            "default_profile": "auto",
                            "profile_model_overrides": {
                                "research_writing": {
                                    "design_codex_model": "custom/paper-plan",
                                    "execute_codex_model": "custom/paper-exec",
                                    "review_codex_model": "custom/paper-rev",
                                }
                            },
                        },
                        session_key="conv-route-rw",
                    )
                    with mock.patch.object(
                        client,
                        "get_cached_rate_limits",
                        side_effect=AssertionError("pool rate limits must be skipped when all stages resolve to custom models"),
                    ):
                        routed = client.route_task(
                            task_summary="Polish LaTeX paper manuscript and verify experiments",
                            target_paths=["paper/main.tex"],
                            session_key="conv-route-rw",
                            cwd=tmp,
                        )
                    self.assertEqual(routed["profile"]["id"], "research_writing")
                    self.assertEqual(routed["account_policy"], "independent")
                    self.assertEqual(routed["stage_bindings"]["plan"]["model"], "custom/paper-plan")
                    self.assertEqual(routed["stage_bindings"]["plan"]["account_policy"], "independent")
                    self.assertEqual(routed["stage_bindings"]["execute"]["model"], "custom/paper-exec")
                    self.assertEqual(routed["stage_bindings"]["execute"]["account_policy"], "independent")
                    self.assertEqual(routed["stage_bindings"]["review"]["model"], "custom/paper-rev")
                    self.assertEqual(routed["stage_bindings"]["review"]["account_policy"], "independent")
                    self.assertTrue(routed["stage_bindings"]["review"]["reasoning_effort"])
                finally:
                    client.shutdown()


if __name__ == "__main__":
    unittest.main()
