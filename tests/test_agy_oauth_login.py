"""Unit tests for the local loopback AGY OAuth browser login flow and MCP boundary."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

from codex_mcp import agy_tools
from codex_mcp.agy.accounts import NativeAccountsManager
from codex_mcp.agy.credentials import SystemCredentialStore
from codex_mcp.agy.oauth_login import AgyOAuthLoginManager
from codex_mcp.agy.service import AgyService
from codex_mcp.agy_bridge import AgyBridge


def _fake_jwt(payload: dict) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "RS256"}).encode("utf-8")).decode("ascii").rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"{header}.{body}.sig"


def _fake_pairs(*, oauth_slot: str | None = None, **_kwargs):
    pairs = [
        {
            "key": "antigravity_enterprise",
            "oauthSlot": "unified",
            "clientId": "884354919052-test.apps.googleusercontent.com",
            "clientSecret": "GOCSPX-test-secret-unified-00000000000000",
            "source": "test",
        },
        {
            "key": "antigravity_default",
            "oauthSlot": "classic",
            "clientId": "1071006060591-test.apps.googleusercontent.com",
            "clientSecret": "GOCSPX-test-secret-classic-00000000000000",
            "source": "test",
        },
    ]
    if oauth_slot == "classic":
        return list(reversed(pairs))
    return pairs


def _http_get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace") if exc.fp else ""


class TestAgyOAuthLogin(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name) / "data"
        self.cred_store = SystemCredentialStore(
            platform="linux",
            home_dir=Path(self._tmp.name) / "home",
            disable_os_keyring=True,
        )
        self.manager = NativeAccountsManager(
            data_dir=self.data_dir,
            credential_store=self.cred_store,
            disable_legacy_migration=True,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_start_callback_enrolls_account_without_changing_active(self) -> None:
        # Pre-seed an active account so we can verify OAuth login never overwrites activeAccountEmail.
        self.manager.enroll_oauth_account(
            email="existing@example.com",
            name="Existing",
            access_token="ya29.existing",
            refresh_token="1//existing-refresh",
            oauth_slot="unified",
        )
        store = self.manager._load_store()
        store["activeAccountEmail"] = "existing@example.com"
        self.manager._save_store(store)

        captured_post: dict = {}

        def fake_post(url: str, form: dict[str, str], timeout: float):
            captured_post["url"] = url
            captured_post["form"] = dict(form)
            return 200, {
                "access_token": "ya29.new-access-token",
                "refresh_token": "1//new-refresh-token",
                "expires_in": 3600,
                "id_token": _fake_jwt({"email": "NewUser@Example.com", "name": "New User"}),
            }

        oauth = AgyOAuthLoginManager(
            on_enroll=self.manager.enroll_oauth_account,
            prefer_unified_fn=lambda: True,
            client_pairs_fn=_fake_pairs,
            http_post_fn=fake_post,
        )
        try:
            started = oauth.start()
            self.assertEqual(started["status"], "pending")
            self.assertIsNotNone(started["authUrl"])
            parsed = urllib.parse.urlsplit(started["authUrl"])
            qs = urllib.parse.parse_qs(parsed.query)
            self.assertEqual(parsed.netloc, "accounts.google.com")
            self.assertEqual(parsed.path, "/o/oauth2/v2/auth")
            self.assertEqual(qs["code_challenge_method"], ["S256"])
            self.assertEqual(qs["access_type"], ["offline"])
            redirect_uri = qs["redirect_uri"][0]
            state = qs["state"][0]

            # Invalid state should be rejected with 400 and keep session pending.
            bad_status, _ = _http_get(f"{redirect_uri}?code=abc&state=wrong-state")
            self.assertEqual(bad_status, 400)
            self.assertEqual(oauth.status()["status"], "pending")

            # Valid callback exchanges code and enrolls account.
            ok_status, html_body = _http_get(f"{redirect_uri}?code=valid-auth-code&state={state}")
            self.assertEqual(ok_status, 200)
            self.assertIn("newuser@example.com", html_body)

            done = oauth.status()
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["email"], "newuser@example.com")
            self.assertFalse(done["existed"])
            self.assertIsNone(done["authUrl"])

            # Verify token exchange received PKCE verifier & code.
            self.assertEqual(captured_post["form"]["code"], "valid-auth-code")
            self.assertTrue(captured_post["form"]["code_verifier"])

            # Verify persisted account in store.
            saved = self.manager._load_store()
            self.assertEqual(saved["activeAccountEmail"], "existing@example.com")
            rec = saved["accounts"]["newuser@example.com"]
            self.assertEqual(rec["oauthSlot"], "unified")
            self.assertEqual(rec["credential"]["refreshToken"], "1//new-refresh-token")
            self.assertTrue(rec["credential"].get("writerId"))
            self.assertEqual(rec["name"], "New User")
        finally:
            oauth.close()

    def test_duplicate_email_updates_existing_account(self) -> None:
        self.manager.enroll_oauth_account(
            email="dup@example.com",
            name="Old Name",
            access_token="ya29.old",
            refresh_token="1//old-refresh",
            oauth_slot="unified",
        )

        def fake_post(url: str, form: dict[str, str], timeout: float):
            return 200, {
                "access_token": "ya29.fresh",
                "refresh_token": "1//fresh-refresh",
                "expires_in": 3600,
                "id_token": _fake_jwt({"email": "dup@example.com", "name": "Updated Name"}),
            }

        oauth = AgyOAuthLoginManager(
            on_enroll=self.manager.enroll_oauth_account,
            prefer_unified_fn=lambda: True,
            client_pairs_fn=_fake_pairs,
            http_post_fn=fake_post,
        )
        try:
            started = oauth.start()
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(started["authUrl"]).query)
            ok_status, _ = _http_get(f"{qs['redirect_uri'][0]}?code=c2&state={qs['state'][0]}")
            self.assertEqual(ok_status, 200)
            done = oauth.status()
            self.assertEqual(done["status"], "completed")
            self.assertTrue(done["existed"])
            rec = self.manager._load_store()["accounts"]["dup@example.com"]
            self.assertEqual(rec["credential"]["refreshToken"], "1//fresh-refresh")
            self.assertEqual(rec["name"], "Updated Name")
        finally:
            oauth.close()

    def test_access_denied_and_cancel_and_missing_client(self) -> None:
        # Missing OAuth client pairs -> oauth_client_unavailable.
        missing = AgyOAuthLoginManager(
            on_enroll=self.manager.enroll_oauth_account,
            client_pairs_fn=lambda **_k: [],
        )
        res = missing.start()
        self.assertEqual(res["status"], "failed")
        self.assertEqual(res["reason"], "oauth_client_unavailable")

        # Access denied callback -> oauth_access_denied.
        oauth = AgyOAuthLoginManager(
            on_enroll=self.manager.enroll_oauth_account,
            client_pairs_fn=_fake_pairs,
        )
        try:
            started = oauth.start()
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(started["authUrl"]).query)
            code, _ = _http_get(f"{qs['redirect_uri'][0]}?error=access_denied&state={qs['state'][0]}")
            self.assertEqual(code, 400)
            st = oauth.status()
            self.assertEqual(st["status"], "failed")
            self.assertEqual(st["reason"], "oauth_access_denied")

            # Restart and cancel cleanly.
            restarted = oauth.start()
            self.assertEqual(restarted["status"], "pending")
            cancelled = oauth.cancel()
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertIsNone(cancelled["authUrl"])
        finally:
            oauth.close()

    def test_mcp_tool_boundary_validates_action_and_sanitizes_output(self) -> None:
        oauth = AgyOAuthLoginManager(
            on_enroll=self.manager.enroll_oauth_account,
            client_pairs_fn=_fake_pairs,
        )
        service = AgyService(
            data_dir=self.data_dir,
            accounts_manager=self.manager,
            oauth_login_manager=oauth,
        )
        bridge = AgyBridge(
            busy=lambda: False,
            data_dir=self.data_dir,
            service_factory=lambda **_k: service,
        )
        try:
            with self.assertRaises(ValueError):
                agy_tools.call_tool("agy-app-oauth-login", {"action": "invalid"}, busy=False, bridge=bridge)

            resp, release = agy_tools.call_tool("agy-app-oauth-login", {"action": "start"}, busy=False, bridge=bridge)
            self.assertIsNone(release)
            sc = resp["structuredContent"]
            self.assertEqual(sc["status"], "pending")
            self.assertTrue(sc["authUrl"].startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
            self.assertNotIn("client_secret", sc["authUrl"])

            resp_cancel, _ = agy_tools.call_tool("agy-app-oauth-login", {"action": "cancel"}, busy=False, bridge=bridge)
            self.assertEqual(resp_cancel["structuredContent"]["status"], "cancelled")
            self.assertIsNone(resp_cancel["structuredContent"]["authUrl"])
        finally:
            bridge.close()

    def test_cancel_during_token_exchange_blocks_enrollment_and_status_overwrite(self) -> None:
        enrolled: list[str] = []

        def spy_enroll(**kwargs):
            enrolled.append(kwargs["email"])
            return self.manager.enroll_oauth_account(**kwargs)

        oauth_ref: list[AgyOAuthLoginManager] = []

        def slow_post(url: str, form: dict[str, str], timeout: float):
            # User cancels while token exchange is in flight!
            oauth_ref[0].cancel()
            return 200, {
                "access_token": "ya29.cancelled-tok",
                "refresh_token": "1//cancelled-refresh",
                "expires_in": 3600,
                "id_token": _fake_jwt({"email": "cancelled@example.com", "name": "Cancelled"}),
            }

        oauth = AgyOAuthLoginManager(
            on_enroll=spy_enroll,
            prefer_unified_fn=lambda: True,
            client_pairs_fn=_fake_pairs,
            http_post_fn=slow_post,
        )
        oauth_ref.append(oauth)
        try:
            started = oauth.start()
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(started["authUrl"]).query)
            status_code, _ = _http_get(f"{qs['redirect_uri'][0]}?code=late-code&state={qs['state'][0]}")
            self.assertEqual(status_code, 400)
            self.assertEqual(enrolled, [])
            self.assertEqual(oauth.status()["status"], "cancelled")
            self.assertNotIn("cancelled@example.com", self.manager._load_store()["accounts"])
        finally:
            oauth.close()

    def test_cancel_after_completed_preserves_completed_and_expiry_wins_over_exchange_failure(self) -> None:
        clock = [1_800_000_000_000]

        def ok_post(url: str, form: dict[str, str], timeout: float):
            return 200, {
                "access_token": "ya29.done",
                "refresh_token": "1//done-refresh",
                "expires_in": 3600,
                "id_token": _fake_jwt({"email": "done@example.com", "name": "Done"}),
            }

        oauth = AgyOAuthLoginManager(
            on_enroll=self.manager.enroll_oauth_account,
            client_pairs_fn=_fake_pairs,
            http_post_fn=ok_post,
            now_ms_fn=lambda: clock[0],
        )
        try:
            started = oauth.start()
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(started["authUrl"]).query)
            code, _ = _http_get(f"{qs['redirect_uri'][0]}?code=ok&state={qs['state'][0]}")
            self.assertEqual(code, 200)
            # Late cancel click after callback already completed must NOT flip completed -> cancelled!
            after_cancel = oauth.cancel()
            self.assertEqual(after_cancel["status"], "completed")
            self.assertEqual(after_cancel["email"], "done@example.com")
        finally:
            oauth.close()

        # Token exchange failure after expiresAtMs passed must resolve as expired/oauth_timeout, not failed!
        def late_fail_post(url: str, form: dict[str, str], timeout: float):
            clock[0] += 305_000
            return 500, {"error": "server_error"}

        oauth_exp = AgyOAuthLoginManager(
            on_enroll=self.manager.enroll_oauth_account,
            client_pairs_fn=_fake_pairs,
            http_post_fn=late_fail_post,
            now_ms_fn=lambda: clock[0],
            timeout_sec=300.0,
        )
        try:
            started = oauth_exp.start()
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(started["authUrl"]).query)
            code, _ = _http_get(f"{qs['redirect_uri'][0]}?code=late&state={qs['state'][0]}")
            self.assertEqual(code, 400)
            st = oauth_exp.status()
            self.assertEqual(st["status"], "expired")
            self.assertEqual(st["reason"], "oauth_timeout")
        finally:
            oauth_exp.close()

    def test_concurrent_backup_refresh_does_not_clobber_newer_oauth_refresh_token(self) -> None:
        now = 1_800_000_000_000
        self.manager.enroll_oauth_account(
            email="race@example.com",
            access_token="ya29.old",
            refresh_token="1//old-rt",
            oauth_slot="unified",
        )
        st = self.manager._load_store()
        st["settings"]["directBackupQueryEnabled"] = True
        self.manager._save_store(st)

        def refresh_with_concurrent_oauth(rt: str, **kw):
            # Simulate OAuth re-enrollment completing while direct refresh is in flight.
            self.manager.enroll_oauth_account(
                email="race@example.com",
                access_token="ya29.oauth-new",
                refresh_token="1//oauth-new-rt",
                oauth_slot="unified",
            )
            return {"accessToken": "ya29.stale-refreshed", "refreshToken": rt, "expiresAt": now + 3600_000}

        mgr = NativeAccountsManager(
            data_dir=self.data_dir,
            credential_store=self.cred_store,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            cloudcode_refresh_token_fn=refresh_with_concurrent_oauth,
            cloudcode_quota_fn=lambda at, **kw: {"snapshot": {"pools": []}},
            now_ms_fn=lambda: now,
            disable_legacy_migration=True,
        )
        res = mgr.refresh_account_quota("race@example.com", manual=True, force=True)
        self.assertTrue(res["ok"])
        saved_cred = mgr._load_store()["accounts"]["race@example.com"]["credential"]
        self.assertEqual(saved_cred["refreshToken"], "1//oauth-new-rt")
        self.assertEqual(saved_cred["accessToken"], "ya29.oauth-new")


if __name__ == "__main__":
    unittest.main()
