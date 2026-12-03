"""Unit tests for user preferences and official reset-credit tools."""

from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
import uuid

from codex_mcp import CodexAppServerClient
from codex_mcp.prefs import DEFAULT_PREFS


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
        defaults = {**DEFAULT_PREFS, "primary_model": "gpt-6.2-sol", "effective_mode": "auto"}
        self.assertEqual(self.client.get_prefs(), defaults)
        self.assertFalse(self.prefs_path.exists())

        self.client.set_prefs({
            "delegation_strategy": "codex_first",
            "mode": "manual",
            "manual_model": "gpt-6.2-astra",
            "orchestration_note": "终审前先检查测试",
            "auto_effort_by_tier": {"complex_task": "max"},
        })
        updated = self.client.set_prefs({
            "auto_effort_by_tier": {"complex_review": "ultra"},
            "reset_credit_policy": {"min_5h_remaining_percent": 100, "max_hours_to_weekly_reset": 0},
        })
        self.assertEqual(updated["delegation_strategy"], "codex_first")
        self.assertEqual(updated["auto_effort_by_tier"], {
            "simple_task": "low",
            "medium_task": "medium",
            "medium_review": "low",
            "complex_task": "max",
            "complex_review": "ultra",
        })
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
        self.assertEqual(new_client.set_prefs(deepcopy(DEFAULT_PREFS)), defaults)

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
            {"auto_effort_by_tier": []},
            {"auto_effort_by_tier": {"complex_review": "minimal"}},
            {"auto_effort_by_tier": {"unknown": "high"}},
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
        self.assertEqual(list(self.root.glob("codex-mcp-dev-prefs.json*")), [self.prefs_path])

    def test_list_models_exposes_current_preferences(self) -> None:
        self.rpc.side_effect = None
        self.rpc.return_value = {"data": [{"id": "gpt-6.2-sol"}]}
        for note in ("First", "Updated"):
            self.client.set_prefs({"orchestration_note": note})
            self.assertEqual(self.client.list_models()["user_prefs"], self.client.get_prefs())
            self.assertEqual(self.client.list_models()["user_prefs"]["orchestration_note"], note)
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
            "auto_primary_model": "user-sol",
            "auto_review_model": "user-astra",
            "auto_effort_by_tier": {"medium_review": "xhigh", "complex_task": "max", "complex_review": "high"},
        })
        for name, invoke, arguments, default_model, default_effort in (
            ("ask", self.client.ask, {"prompt": "Check"}, "user-sol", "xhigh"),
            ("run_task", self.client.run_task, {"prompt": "Check"}, "user-sol", "max"),
            ("start_task", self._start_task, {"prompt": "Check"}, "user-sol", "max"),
            ("review", self.client.review, {"acceptance_criteria": "Check"}, "user-astra", "high"),
            (
                "scoped review", self.client.review,
                {"acceptance_criteria": "Check", "paths": ["src/"]}, "user-astra", "xhigh",
            ),
            (
                "review with empty paths", self.client.review,
                {"acceptance_criteria": "Check", "paths": []}, "user-astra", "high",
            ),
            ("generate_image", self.client.generate_image, {"prompt": "Check"}, "user-sol", None),
        ):
            with self.subTest(name=name):
                result = invoke(cwd=self.cwd, **arguments)
                self.assertEqual(result["model"], default_model)
                self.assertEqual(result["reasoning_effort"], default_effort)
                result = invoke(cwd=self.cwd, model="other-sol", reasoning_effort="ultra", **arguments)
                self.assertEqual(result["model"], "other-sol")
                self.assertEqual(result["reasoning_effort"], "ultra")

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
