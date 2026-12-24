"""Unit tests for quota normalization and optional CloudCode backup quota fetching."""

from __future__ import annotations

import unittest

from codex_mcp.agy.cloudcode import (
    CloudCodeError,
    fetch_account_quota_via_cloudcode,
    refresh_oauth_access_token,
)
from codex_mcp.agy.quota_parser import build_quota_snapshot, normalize_subscription_tier


class TestQuotaParserAndCloudCode(unittest.TestCase):
    def test_normalize_subscription_tier(self) -> None:
        self.assertEqual(normalize_subscription_tier("g1-pro-tier")["tierName"], "Google AI Pro")
        self.assertEqual(normalize_subscription_tier("ultra 20x")["tierName"], "Google AI Ultra 20x")
        self.assertEqual(normalize_subscription_tier("free-tier")["tierName"], "Free")

    def test_organization_tiers_precede_generic_pro_and_standard(self) -> None:
        for code, name, variants in (
            ("TEAM_PREMIUM", "Team Premium", ("team-premium", "Team Premium Pro")),
            ("TEAM_STANDARD", "Team Standard", ("team-standard", "Team Standard Pro")),
            ("ENTERPRISE", "Gemini Enterprise", ("enterprise-standard", "Gemini Enterprise Pro")),
            ("WORKSPACE", "Google Workspace", ("workspace_standard", "Google Workspace Pro")),
        ):
            for raw in (code, name, *variants):
                with self.subTest(raw=raw):
                    self.assertEqual(normalize_subscription_tier(raw), {
                        "tierCode": code, "tierName": name, "rawTier": raw,
                    })

    def test_cloudcode_tier_names_and_active_paid_selection(self) -> None:
        for tier, expected in (
            ({"id": "standard-tier", "displayName": "Team Standard"}, "Team Standard"),
            ({"id": "t42", "display_name": "Team Premium"}, "Team Premium"),
            ({"id": "t43", "name": "Gemini Enterprise"}, "Gemini Enterprise"),
            ({"id": "workspace-tier", "displayName": "Gemini Enterprise"}, "Gemini Enterprise"),
            ({"id": "t44", "displayName": "Google Workspace"}, "Google Workspace"),
            ({"id": "g1-ultra", "quotaMultiplier": 5}, "Google AI Ultra 5x"),
            ({"id": "g1-pro-tier"}, "Google AI Pro"),
            ({"id": "plus-tier"}, "Google AI Plus"),
            ({"id": "free-tier"}, "Free"),
        ):
            with self.subTest(tier=tier):
                def fake_http(url, **kwargs):
                    payload = {"allowedTiers": [
                        {"id": "free-tier", "isActive": True}, {**tier, "selected": True},
                    ]} if url.endswith(":loadCodeAssist") else {}
                    return {"ok": True, "status": 200, "json": payload}

                result = fetch_account_quota_via_cloudcode("at", http_fn=fake_http)
                self.assertEqual(result["tierName"], expected)
                self.assertEqual(result["snapshot"]["planTierName"], expected)

    def test_gemini_helium_group_classified_as_shared_gemini_main(self) -> None:
        now = 1_797_000_000_000
        snap = build_quota_snapshot(
            quota_summary_res={
                "groups": [
                    {
                        "groupId": "helium-pool",
                        "displayName": "Helium Models",
                        "modelIds": ["gemini-helium-high", "gemini-helium-medium"],
                        "buckets": [
                            {"bucketId": "helium-5h", "window": "5h", "remainingFraction": 0.85, "resetTime": "2026-12-25T00:00:00Z"},
                        ],
                    }
                ]
            },
            now_ms=now,
        )
        self.assertEqual(len(snap["pools"]), 1)
        self.assertEqual(snap["pools"][0]["poolKey"], "shared_gemini_main")
        self.assertAlmostEqual(snap["pools"][0]["buckets"][0]["remainingPct"], 85.0, places=4)

    def test_neon_and_helium_merge_by_window_and_custom_bucket_id(self) -> None:
        now = 1_797_000_000_000
        neon = {"groupId": "neon", "buckets": [
            {"bucketId": "neon-5h", "remainingFraction": 0.2, "resetAtMs": now + 1000},
            {"window": "weekly", "remainingFraction": 0.5, "resetAtMs": now + 3000},
            {"window": "daily"},
            {"bucketId": "a", "window": "48h", "remainingFraction": 0.8},
            {"bucketId": "b", "window": "14d", "remainingFraction": 0.7},
        ]}
        helium = {"groupId": "helium", "buckets": [
            {"bucketId": "helium-5h", "remainingFraction": 0.9, "resetAtMs": now - 1000},
            {"window": "7d", "remainingFraction": 0.5, "resetAtMs": now + 2000},
            {"window": "24h", "remainingFraction": 0},
            {"bucketId": "a", "window": "48h", "remainingFraction": 0.3},
            {"bucketId": "c", "window": "48h", "remainingFraction": 0.4},
        ]}
        for groups in ([neon, helium], [helium, neon]):
            snap = build_quota_snapshot(quota_summary_res={"groups": groups}, now_ms=now)
            pool, = snap["pools"]
            self.assertEqual(pool["poolKey"], "shared_gemini_main")
            self.assertEqual(len(pool["buckets"]), 6)
            windows = {b["windowKey"]: b for b in pool["buckets"]}
            self.assertEqual(windows["5h"]["remainingPct"], 20)
            self.assertEqual(windows["5h"]["resetAtMs"], now + 1000)
            self.assertFalse(windows["5h"]["isResetPassed"])
            self.assertEqual(windows["weekly"]["resetAtMs"], now + 2000)
            self.assertTrue(windows["daily"]["isExhausted"])
            custom = {b["bucketId"]: b["remainingFraction"] for b in pool["buckets"] if b["windowKey"] == "custom"}
            self.assertEqual(custom, {"a": 0.3, "b": 0.7, "c": 0.4})

    def test_exhausted_active_bucket_never_inherits_passed_reset_or_earlier_unlock(self) -> None:
        now = 1_797_000_000_000
        neon_exhausted = {"groupId": "neon", "buckets": [
            {"bucketId": "neon-5h", "remainingFraction": 0.0, "resetAtMs": now + 3 * 3600_000},
            {"window": "weekly", "remainingFraction": 0.8, "resetAtMs": now + 5 * 86_400_000},
        ]}
        helium_reset_passed = {"groupId": "helium", "buckets": [
            {"bucketId": "helium-5h", "remainingFraction": 0.9, "resetAtMs": now - 3600_000},
        ]}
        for groups in ([neon_exhausted, helium_reset_passed], [helium_reset_passed, neon_exhausted]):
            snap = build_quota_snapshot(quota_summary_res={"groups": groups}, now_ms=now)
            five_h = next(b for b in snap["pools"][0]["buckets"] if b["windowKey"] == "5h")
            self.assertTrue(five_h["isExhausted"])
            self.assertEqual(five_h["resetAtMs"], now + 3 * 3600_000)
            self.assertFalse(five_h["isResetPassed"])

        # Two exhausted 5h buckets must keep the later reset time.
        helium_also_exhausted = {"groupId": "helium", "buckets": [
            {"bucketId": "helium-5h", "remainingFraction": 0.0, "resetAtMs": now + 3600_000},
        ]}
        for groups in ([neon_exhausted, helium_also_exhausted], [helium_also_exhausted, neon_exhausted]):
            snap = build_quota_snapshot(quota_summary_res={"groups": groups}, now_ms=now)
            five_h = next(b for b in snap["pools"][0]["buckets"] if b["windowKey"] == "5h")
            self.assertTrue(five_h["isExhausted"])
            self.assertEqual(five_h["resetAtMs"], now + 3 * 3600_000)
            self.assertFalse(five_h["isResetPassed"])

        # Exhausted winner missing resetAtMs must NOT borrow another group's future resetAtMs.
        neon_no_reset = {"groupId": "neon", "buckets": [
            {"bucketId": "neon-5h", "remainingFraction": 0.0},
        ]}
        helium_short_reset = {"groupId": "helium", "buckets": [
            {"bucketId": "helium-5h", "remainingFraction": 0.9, "resetAtMs": now + 60_000},
        ]}
        for groups in ([neon_no_reset, helium_short_reset], [helium_short_reset, neon_no_reset]):
            snap = build_quota_snapshot(quota_summary_res={"groups": groups}, now_ms=now)
            five_h = next(b for b in snap["pools"][0]["buckets"] if b["windowKey"] == "5h")
            self.assertTrue(five_h["isExhausted"])
            self.assertIsNone(five_h["resetAtMs"])
            self.assertFalse(five_h["isResetPassed"])

        # Active non-reset-passed bucket (80%) must outrank a reset-passed bucket (0%).
        neon_active_80 = {"groupId": "neon", "buckets": [
            {"bucketId": "neon-5h", "remainingFraction": 0.8, "resetAtMs": now + 3600_000},
        ]}
        helium_passed_0 = {"groupId": "helium", "buckets": [
            {"bucketId": "helium-5h", "remainingFraction": 0.0, "resetAtMs": now - 60_000},
        ]}
        for groups in ([neon_active_80, helium_passed_0], [helium_passed_0, neon_active_80]):
            snap = build_quota_snapshot(quota_summary_res={"groups": groups}, now_ms=now)
            five_h = next(b for b in snap["pools"][0]["buckets"] if b["windowKey"] == "5h")
            self.assertAlmostEqual(five_h["remainingPct"], 80.0, places=4)
            self.assertEqual(five_h["resetAtMs"], now + 3600_000)
            self.assertFalse(five_h["isResetPassed"])

    def test_explicit_nonstandard_duration_ms_never_collides_with_7d_weekly(self) -> None:
        now = 1_797_000_000_000
        neon = {"groupId": "neon", "buckets": [
            {"bucketId": "burst-48h", "windowDurationMs": 48 * 3600_000, "remainingFraction": 0.0, "resetAtMs": now + 3600_000},
        ]}
        helium = {"groupId": "helium", "buckets": [
            {"bucketId": "gemini-weekly", "window": "7d", "remainingFraction": 0.8, "resetAtMs": now + 5 * 86_400_000},
        ]}
        for groups in ([neon, helium], [helium, neon]):
            snap = build_quota_snapshot(quota_summary_res={"groups": groups}, now_ms=now)
            buckets = {b["bucketId"]: b for b in snap["pools"][0]["buckets"]}
            self.assertEqual(set(buckets), {"burst-48h", "gemini-weekly"})
            self.assertEqual(buckets["burst-48h"]["windowKey"], "custom")
            self.assertEqual(buckets["burst-48h"]["windowDurationMs"], 48 * 3600_000)
            self.assertEqual(buckets["gemini-weekly"]["windowKey"], "weekly")
            self.assertAlmostEqual(buckets["gemini-weekly"]["remainingPct"], 80.0, places=4)

    def test_build_quota_snapshot_preserves_float_tail_precision(self) -> None:
        now = 1_797_000_000_000
        snap = build_quota_snapshot(
            user_status_res={"userStatus": {"userTier": {"id": "g1-pro-tier", "name": "Google AI Pro"}}},
            quota_summary_res={
                "groups": [
                    {
                        "groupId": "gemini",
                        "displayName": "Gemini Models",
                        "buckets": [
                            {"bucketId": "gemini-5h", "window": "5h", "remainingFraction": 0.99, "resetTime": "2026-12-20T00:00:00Z"},
                            {"bucketId": "gemini-weekly", "window": "weekly", "remainingFraction": 0.0061, "resetTime": "2026-12-25T00:00:00Z"},
                        ],
                    },
                    {
                        "groupId": "3p",
                        "displayName": "Claude and GPT models",
                        "buckets": [
                            {"bucketId": "3p-5h", "window": "5h", "remainingFraction": 1.0},
                            {"bucketId": "3p-weekly", "window": "weekly", "remainingFraction": 1.0},
                        ],
                    },
                ]
            },
            now_ms=now,
        )
        self.assertEqual(snap["planTierName"], "Google AI Pro")
        self.assertEqual(len(snap["pools"]), 2)
        weekly = next(b for b in snap["pools"][0]["buckets"] if b["windowKey"] == "weekly")
        self.assertAlmostEqual(weekly["remainingPct"], 0.61, places=4)
        self.assertEqual(weekly["windowDurationMs"], 7 * 24 * 3600 * 1000)

    def test_daily_window_not_misclassified_as_weekly_and_missing_fraction_not_zero(self) -> None:
        now = 1_797_000_000_000
        snap = build_quota_snapshot(
            quota_summary_res={
                "groups": [
                    {
                        "groupId": "gemini",
                        "displayName": "Gemini Models",
                        "buckets": [
                            {"bucketId": "gemini-24h", "window": "24h", "remainingFraction": 0.5, "resetTime": "2026-12-20T00:00:00Z"},
                            {"bucketId": "gemini-weekly", "window": "weekly", "resetTime": "2026-12-25T00:00:00Z"},
                        ],
                    }
                ]
            },
            now_ms=now,
        )
        buckets = snap["pools"][0]["buckets"]
        daily = next(b for b in buckets if b["bucketId"] == "gemini-24h")
        weekly = next(b for b in buckets if b["bucketId"] == "gemini-weekly")
        self.assertEqual(daily["windowKey"], "daily")
        self.assertEqual(daily["windowDurationMs"], 24 * 3600 * 1000)
        # Missing remainingFraction without explicit isExhausted=true must remain None (not 0.0)
        self.assertIsNone(weekly["remainingPct"])
        self.assertFalse(weekly["isExhausted"])

    def test_explicit_24h_or_duration_overrides_weekly_bucket_id(self) -> None:
        now = 1_797_000_000_000
        snap = build_quota_snapshot(
            quota_summary_res={
                "groups": [
                    {
                        "groupId": "gemini",
                        "displayName": "Gemini Models",
                        "buckets": [
                            {"bucketId": "weekly-sub-bucket", "window": "24h", "remainingFraction": 0.4, "resetTime": "2026-12-20T00:00:00Z"},
                            {"bucketId": "weekly-explicit-dur", "window": "weekly", "windowDurationMs": 86_400_000, "remainingFraction": 0.6, "resetTime": "2026-12-20T00:00:00Z"},
                        ],
                    }
                ]
            },
            now_ms=now,
        )
        for b in snap["pools"][0]["buckets"]:
            self.assertEqual(b["windowKey"], "daily")
            self.assertEqual(b["windowDurationMs"], 24 * 3600 * 1000)

    def test_explicit_48h_and_14d_windows_never_classified_as_7d_weekly(self) -> None:
        now = 1_797_000_000_000
        snap = build_quota_snapshot(
            quota_summary_res={
                "groups": [
                    {
                        "groupId": "gemini",
                        "displayName": "Gemini Models",
                        "buckets": [
                            {"bucketId": "weekly-48h", "window": "48h", "remainingFraction": 0.5, "resetTime": "2026-12-20T00:00:00Z"},
                            {"bucketId": "weekly-14d", "window": "14d", "remainingFraction": 0.5, "resetTime": "2026-12-20T00:00:00Z"},
                        ],
                    }
                ]
            },
            now_ms=now,
        )
        buckets = {b["bucketId"]: b for b in snap["pools"][0]["buckets"]}
        self.assertEqual(buckets["weekly-48h"]["windowKey"], "custom")
        self.assertEqual(buckets["weekly-48h"]["windowDurationMs"], 48 * 3600 * 1000)
        self.assertEqual(buckets["weekly-14d"]["windowKey"], "custom")
        self.assertEqual(buckets["weekly-14d"]["windowDurationMs"], 14 * 24 * 3600 * 1000)

    def test_oauth_refresh_falls_back_to_second_slot_pair(self) -> None:
        calls: list[str] = []

        def fake_http(url, *, method="POST", headers=None, body=None, timeout_sec=10.0):
            text = body.decode("utf-8") if body else ""
            calls.append(text)
            if "client-classic" in text:
                return {"ok": False, "status": 401, "json": {"error": "unauthorized_client"}, "text": ""}
            return {"ok": True, "status": 200, "json": {"access_token": "fresh-at", "expires_in": 3600}, "text": ""}

        pairs = [
            {"key": "antigravity_default", "oauthSlot": "classic", "clientId": "client-classic", "clientSecret": "sec1"},
            {"key": "antigravity_enterprise", "oauthSlot": "unified", "clientId": "client-unified", "clientSecret": "sec2"},
        ]
        res = refresh_oauth_access_token("rt-1", oauth_slot="classic", explicit_pairs=pairs, http_fn=fake_http, now_ms=1_000_000)
        self.assertEqual(len(calls), 2)
        self.assertEqual(res["accessToken"], "fresh-at")
        self.assertEqual(res["oauthSlot"], "unified")

    def test_oauth_invalid_grant_invalidates_credentials(self) -> None:
        with self.assertRaises(CloudCodeError) as ctx:
            refresh_oauth_access_token(
                "rt", explicit_pairs=[{"key": "antigravity_default", "clientId": "client", "clientSecret": "secret"}],
                http_fn=lambda *args, **kwargs: {"status": 400, "json": {"error": "invalid_grant"}},
            )
        self.assertTrue(ctx.exception.is_auth_invalid)
        self.assertFalse(ctx.exception.is_cloudcode_forbidden)

        for status, payload in ((400, {"error": "invalid_request"}), (401, {})):
            with self.subTest(status=status, payload=payload):
                with self.assertRaises(CloudCodeError) as ctx_other:
                    refresh_oauth_access_token(
                        "rt", explicit_pairs=[{"key": "antigravity_default", "clientId": "client", "clientSecret": "secret"}],
                        http_fn=lambda *args, **kwargs: {"status": status, "json": payload},
                    )
                self.assertFalse(ctx_other.exception.is_auth_invalid)

    def test_cloudcode_concurrent_403_not_masked_by_sibling_timeout(self) -> None:
        def fake_http(url, **kwargs):
            if url.endswith(":loadCodeAssist"):
                return {"ok": True, "status": 200, "json": {"cloudaicompanionProject": "p1"}}
            if url.endswith(":fetchAvailableModels"):
                return {"ok": False, "status": 403, "text": "permission denied"}
            raise TimeoutError("summary timed out")

        with self.assertRaises(CloudCodeError) as ctx:
            fetch_account_quota_via_cloudcode("at", http_fn=fake_http)
        self.assertEqual(ctx.exception.status, 403)
        self.assertFalse(ctx.exception.is_auth_invalid)
        self.assertTrue(ctx.exception.is_cloudcode_forbidden)

    def test_cloudcode_rejections_do_not_invalidate_oauth(self) -> None:
        for endpoint in ("loadCodeAssist", "fetchAvailableModels", "retrieveUserQuotaSummary"):
            for status in (401, 403):
                for message in ("permission denied", "VALIDATION_REQUIRED", "ACCOUNT_SUSPENDED"):
                    with self.subTest(endpoint=endpoint, status=status, message=message):
                        def fake_http(url, **kwargs):
                            if url.endswith(":" + endpoint):
                                return {"ok": False, "status": status, "text": message}
                            return {"ok": True, "status": 200, "json": {}}

                        with self.assertRaises(CloudCodeError) as ctx:
                            fetch_account_quota_via_cloudcode("at", http_fn=fake_http)
                        error = ctx.exception
                        self.assertEqual(error.status, status)
                        self.assertFalse(error.is_auth_invalid)
                        self.assertEqual(error.is_cloudcode_forbidden, message != "ACCOUNT_SUSPENDED")
                        self.assertEqual(error.is_suspended, message == "ACCOUNT_SUSPENDED")
                        self.assertEqual(error.is_validation_required, message == "VALIDATION_REQUIRED")

    def test_cloudcode_handles_429_and_403_suspended(self) -> None:
        def fake_429(url, **kwargs):
            return {"ok": False, "status": 429, "json": {}, "text": "rate limit", "retryAfter": "180"}

        with self.assertRaises(CloudCodeError) as ctx:
            fetch_account_quota_via_cloudcode("at", http_fn=fake_429)
        self.assertEqual(ctx.exception.status, 429)
        self.assertEqual(ctx.exception.retry_after_ms, 180_000)

        def fake_suspended(url, **kwargs):
            return {"ok": False, "status": 403, "json": {}, "text": "ACCOUNT_SUSPENDED: tos violation"}

        with self.assertRaises(CloudCodeError) as ctx2:
            fetch_account_quota_via_cloudcode("at", http_fn=fake_suspended)
        self.assertTrue(ctx2.exception.is_suspended)
