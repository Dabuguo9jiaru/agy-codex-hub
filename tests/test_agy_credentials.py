"""Unit tests for native Python AGY slotted credential storage, protobuf topics, and rollback."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from codex_mcp.agy.credentials import (
    KEYRING_CLASSIC_ACCOUNT,
    KEYRING_UNIFIED_ACCOUNT,
    SystemCredentialStore,
    build_unified_oauth_token_topic_base64,
    build_unified_user_status_topic_base64,
    extract_credential_from_snapshot,
    parse_unified_oauth_token_topic_base64,
    parse_unified_user_status_topic_base64,
    read_state_db_items,
)


class _MockKeyring:
    def __init__(self) -> None:
        self.slots: dict[str, str] = {}

    def read(self, account: str) -> str | None:
        return self.slots.get(account)

    def write(self, account: str, secret: str) -> dict[str, object]:
        self.slots[account] = secret
        return {"ok": True, "account": account}

    def delete(self, account: str) -> dict[str, object]:
        self.slots.pop(account, None)
        return {"ok": True, "account": account}


class TestNativeCredentials(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.keyring = _MockKeyring()
        self.store = SystemCredentialStore(
            home_dir=self.home,
            platform="win32",
            keyring_backend=self.keyring,
        )

    def test_protobuf_topic_round_trip(self) -> None:
        tok_b64 = build_unified_oauth_token_topic_base64(
            access_token="at-123",
            refresh_token="rt-456",
            expiry_seconds=1800000000,
            id_token="jwt-789",
        )
        parsed = parse_unified_oauth_token_topic_base64(tok_b64)
        self.assertEqual(parsed, {
            "accessToken": "at-123",
            "tokenType": "Bearer",
            "refreshToken": "rt-456",
            "expirySeconds": 1800000000,
            "idToken": "jwt-789",
        })
        user_b64 = build_unified_user_status_topic_base64(email="alice@example.test", name="Alice")
        self.assertEqual(parse_unified_user_status_topic_base64(user_b64), {"email": "alice@example.test", "name": "Alice"})

    def test_slotted_apply_unified_and_classic_with_rollback(self) -> None:
        # Prepare app_storage.json and credential-user-scope
        self.store.app_data_antigravity_dir.mkdir(parents=True, exist_ok=True)
        self.store.app_storage_path.write_text(
            json.dumps({"agy.onboarding.lastLoginUsername": "old@example.test", "other": 1}),
            encoding="utf-8",
        )
        (self.store.app_data_antigravity_dir / "credential-user-scope").write_text("userA", encoding="utf-8")

        # Initial state: classic credential
        res1 = self.store.apply_credential(
            email="old@example.test",
            name="Old",
            access_token="old-at",
            refresh_token="old-rt",
            oauth_slot="classic",
        )
        self.assertTrue(res1["ok"])
        self.assertIn(KEYRING_CLASSIC_ACCOUNT, self.keyring.slots)
        self.assertNotIn(KEYRING_UNIFIED_ACCOUNT, self.keyring.slots)
        self.assertFalse(self.store.is_unified_session_active())

        snap = self.store.capture_snapshot()
        extracted = extract_credential_from_snapshot(snap, "old@example.test")
        self.assertIsNotNone(extracted)
        self.assertEqual(extracted["refreshToken"], "old-rt")

        # Switch to unified with oversized id_token (>2500B on Windows)
        big_id_token = "x" * 2600
        res2 = self.store.apply_credential(
            email="new@example.test",
            name="New",
            access_token="new-at",
            refresh_token="new-rt",
            id_token=big_id_token,
            oauth_slot="unified",
        )
        self.assertTrue(res2["ok"])
        self.assertIn(KEYRING_UNIFIED_ACCOUNT, self.keyring.slots)
        self.assertNotIn(KEYRING_CLASSIC_ACCOUNT, self.keyring.slots)
        self.assertTrue(self.store.is_unified_session_active())
        unified_payload = json.loads(self.keyring.slots[KEYRING_UNIFIED_ACCOUNT])
        self.assertTrue(unified_payload["unified"])
        self.assertEqual(len(unified_payload["writer_id"]), 43)
        self.assertNotIn("id_token", unified_payload)  # dropped to stay under 2560B Windows limit
        app_storage = json.loads(self.store.app_storage_path.read_text(encoding="utf-8"))
        self.assertEqual(app_storage["agy.onboarding.lastLoginUsername"], "new@example.test")

        # Restore snapshot -> classic restored, unified deleted, flag removed, app_storage restored
        rb = self.store.restore_snapshot(snap)
        self.assertTrue(rb["ok"])
        self.assertIn(KEYRING_CLASSIC_ACCOUNT, self.keyring.slots)
        self.assertNotIn(KEYRING_UNIFIED_ACCOUNT, self.keyring.slots)
        self.assertFalse(self.store.is_unified_session_active())
        app_storage_after = json.loads(self.store.app_storage_path.read_text(encoding="utf-8"))
        self.assertEqual(app_storage_after["agy.onboarding.lastLoginUsername"], "old@example.test")

    def test_legacy_state_db_sync_when_present(self) -> None:
        db_path = self.store.desktop_db_candidates[0]
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        with conn:
            conn.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value TEXT)")
        conn.close()

        res = self.store.apply_credential(
            email="legacy@example.test",
            name="Legacy",
            access_token="at-leg",
            refresh_token="rt-leg",
            oauth_slot="classic",
        )
        self.assertTrue(res["ok"])
        self.assertFalse(res["stepResults"]["desktopDb"].get("skipped", False))
        items = read_state_db_items(db_path, ("antigravityUnifiedStateSync.oauthToken", "antigravityUnifiedStateSync.userStatus"))
        self.assertEqual(parse_unified_oauth_token_topic_base64(items["antigravityUnifiedStateSync.oauthToken"])["refreshToken"], "rt-leg")
        self.assertEqual(parse_unified_user_status_topic_base64(items["antigravityUnifiedStateSync.userStatus"])["email"], "legacy@example.test")
