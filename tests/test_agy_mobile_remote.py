"""Tests for Antigravity Mobile Remote Guard, mobileReady tags, and chat remote tools."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse

from codex_mcp import agy_tools
from codex_mcp.agy.accounts import NativeAccountsManager, is_remote_supported_tier
from codex_mcp.agy.auto_switch import AutoSwitchController, select_auto_switch_candidate
from codex_mcp.agy.credentials import SystemCredentialStore
from codex_mcp.agy.service import AgyService
from codex_mcp.agy_bridge import RestartRelease


class _MemKeyring:
    def __init__(self) -> None:
        self.slots: dict[str, str] = {}

    def read(self, account: str) -> str | None:
        return self.slots.get(account)

    def write(self, account: str, secret: str) -> dict[str, object]:
        self.slots[account] = secret
        return {"ok": True}

    def delete(self, account: str) -> dict[str, object]:
        self.slots.pop(account, None)
        return {"ok": True}


def _quota_snapshot(h_pct: float, w_pct: float, now_ms: int, *, w_offset_h: float = 48.0) -> dict:
    return {
        "pools": [
            {
                "poolKey": "shared_gemini_main",
                "buckets": [
                    {
                        "windowKey": "5h",
                        "remainingPct": h_pct,
                        "resetAtMs": now_ms + 3 * 3600_000,
                        "isResetPassed": False,
                    },
                    {
                        "windowKey": "weekly",
                        "remainingPct": w_pct,
                        "resetAtMs": now_ms + int(w_offset_h * 3600_000),
                        "isResetPassed": False,
                    },
                ],
            }
        ]
    }


class TestAgyMobileRemote(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.home = self.root / "home"
        self.home.mkdir()
        self.now = 1_800_000_000_000
        self.keyring = _MemKeyring()
        self.cred = SystemCredentialStore(home_dir=self.home, platform="win32", keyring_backend=self.keyring)
        self.mgr = NativeAccountsManager(
            data_dir=self.data_dir,
            credential_store=self.cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            disable_legacy_migration=True,
            now_ms_fn=lambda: self.now,
        )
        # Seed three accounts: active (US), non-mobile standby, mobile-ready US standby, and Enterprise standby
        self._seed_accounts()
        self.fake_exe = self.root / "Antigravity.exe"
        self.fake_exe.write_text("exe", encoding="utf-8")
        self.snap = {
            "hostPid": 100,
            "hostExe": str(self.fake_exe),
            "hostStart": 100,
            "platform": "win32",
            "services": [{"pid": 200, "start": 200, "exe": str(self.root / "language_server.exe")}],
        }
        self.svc = AgyService(
            data_dir=self.data_dir,
            accounts_manager=self.mgr,
            now_ms_fn=lambda: self.now,
            resolve_executable_fn=lambda: str(self.fake_exe),
            get_host_pid_fn=lambda _exe=None: 100,
            capture_services_fn=lambda **_kw: self.snap,
            reload_service_fn=lambda **_kw: {"ok": True, "reloading": True},
            relaunch_fn=lambda **_kw: {"ok": True, "relaunching": True},
        )
        self.addCleanup(self.svc.close)

    def _seed_accounts(self) -> None:
        for email, tier_name, h_pct, w_pct, w_off, mobile_ready in (
            ("active@example.test", "Google AI Pro", 8.0, 50.0, 96.0, True),
            ("cn-standby@example.test", "Google AI Pro", 95.0, 90.0, 24.0, False),
            ("us-mobile@example.test", "Google AI Ultra", 85.0, 80.0, 48.0, True),
            ("corp@example.test", "Gemini Enterprise", 90.0, 95.0, 12.0, True),
        ):
            self.mgr.enroll_oauth_account(
                email=email,
                name=email.split("@")[0],
                access_token="at",
                refresh_token=f"rt-{email}",
            )
            store = self.mgr._load_store()
            rec = store["accounts"][email]
            rec["tierName"] = tier_name
            rec["quotaSnapshot"] = _quota_snapshot(h_pct, w_pct, self.now, w_offset_h=w_off)
            rec["lastQuotaUpdatedAtMs"] = self.now - 1000
            rec["mobileReady"] = mobile_ready
            self.mgr._save_store(store)
        store = self.mgr._load_store()
        store["activeAccountEmail"] = "active@example.test"
        self.mgr._save_store(store)

    def test_enterprise_tier_detection_and_settings_persistence(self) -> None:
        self.assertTrue(is_remote_supported_tier("pro", "Google AI Pro"))
        self.assertFalse(is_remote_supported_tier("g1-enterprise", "Gemini Enterprise"))

        ov = self.svc.get_overview(include_auto_switch=True)
        self.assertEqual(ov["remoteClientMode"], "mobile_app")
        self.assertFalse(ov["mobileRemoteGuardEnabled"])
        self.assertFalse(ov["remotePreferFullRestart"])
        self.assertTrue(ov["autoSwitch"]["autoResumeAfterSwitch"])
        self.assertIsNone(ov["autoSwitch"]["lastAutoResume"])
        by_email = {a["email"]: a for a in ov["accounts"]}
        self.assertTrue(by_email["us-mobile@example.test"]["mobileReady"])
        self.assertTrue(by_email["us-mobile@example.test"]["remoteSupported"])
        self.assertFalse(by_email["cn-standby@example.test"]["mobileReady"])
        self.assertFalse(by_email["corp@example.test"]["remoteSupported"])

        res = self.svc.set_auto_switch({
            "remoteClientMode": "web",
            "mobileRemoteGuardEnabled": True,
            "remotePreferFullRestart": False,
            "mobileReadyAccountId": by_email["cn-standby@example.test"]["accountId"],
            "mobileReady": True,
        })
        self.assertEqual(res["remoteClientMode"], "web")
        self.assertTrue(res["mobileRemoteGuardEnabled"])
        self.assertFalse(res["remotePreferFullRestart"])
        self.assertEqual(res["updatedAccountMobileReady"]["email"], "cn-standby@example.test")
        self.assertTrue(res["updatedAccountMobileReady"]["mobileReady"])

    def test_mobile_remote_guard_filters_candidates_and_suppresses_early_switch(self) -> None:
        ov = self.svc.get_overview(include_auto_switch=True)
        # Without remote guard: corp (Enterprise, earliest 12h) or cn-standby (24h) ranks ahead of us-mobile (48h)
        cand_no_guard = select_auto_switch_candidate(
            ov["accounts"], "active@example.test", float(self.now), require_mobile_ready=False,
        )
        self.assertEqual(cand_no_guard["email"], "corp@example.test")

        # With require_mobile_ready=True: skips Enterprise corp@ and non-mobile cn-standby@, selects us-mobile@!
        cand_guard = select_auto_switch_candidate(
            ov["accounts"], "active@example.test", float(self.now), require_mobile_ready=True,
        )
        self.assertEqual(cand_guard["email"], "us-mobile@example.test")

        # Controller under mobileRemoteGuardEnabled=True must NOT trigger proactive or low_quota_buffer switch
        commits: list[dict] = []
        accounts_list = ov["accounts"]
        ctrl = AutoSwitchController(
            data_dir=self.data_dir / "auto-switch-test-1",
            read_overview=lambda: {
                "active": {"email": "active@example.test", "source": "host_live"},
                "accounts": [{**a, "hasRefreshToken": True} for a in accounts_list],
                "directBackupQueryEnabled": False,
                "mobileRemoteGuardEnabled": True,
                "switchPending": False,
            },
            probe_trajectories=lambda **_kw: {"trajectories": [], "activeEmail": "active@example.test"},
            read_host_quota=lambda _v: next(a for a in accounts_list if a["isActive"]),
            commit_switch=lambda req: commits.append(req) or {"status": "restart_scheduled"},
            now_ms_fn=lambda: self.now,
        )
        self.addCleanup(ctrl.close)
        ctrl.configure({"enabled": True, "proactiveEarliestReset": True, "lowQuotaThresholdPct": 10.0})
        ctrl.evaluate_once()
        ctrl.evaluate_once()
        self.assertEqual(commits, [])
        self.assertEqual(ctrl.state()["status"], "watching")

        # If no mobileReady standby exists under remote guard, status reports no_mobile_ready_candidates
        no_mobile_accounts = [
            {**a, "mobileReady": False, "hasRefreshToken": True}
            for a in accounts_list
        ]
        ctrl2 = AutoSwitchController(
            data_dir=self.data_dir / "auto-switch-test-2",
            read_overview=lambda: {
                "active": {"email": "active@example.test", "source": "host_live"},
                "accounts": no_mobile_accounts,
                "directBackupQueryEnabled": False,
                "mobileRemoteGuardEnabled": True,
                "switchPending": False,
            },
            probe_trajectories=lambda **_kw: {"trajectories": [], "activeEmail": "active@example.test"},
            read_host_quota=lambda _v: no_mobile_accounts[0],
            commit_switch=lambda req: commits.append(req) or {"status": "restart_scheduled"},
            now_ms_fn=lambda: self.now,
        )
        self.addCleanup(ctrl2.close)
        ctrl2.configure({"enabled": True, "lowQuotaThresholdPct": 10.0})
        ctrl2.evaluate_once()
        self.assertEqual(ctrl2.state()["status"], "blocked_no_candidates")
        self.assertEqual(ctrl2.state()["reasonCode"], "no_mobile_ready_candidates")

    def test_guard_scopes_surplus_to_mobile_standbys(self) -> None:
        store = self.mgr._load_store()
        store["accounts"]["us-mobile@example.test"]["quotaSnapshot"] = _quota_snapshot(90, 8, self.now)
        self.mgr._save_store(store)
        for guard, expected in ((False, "low_weekly_warning"), (True, "ready")):
            self.svc.set_auto_switch({"mobileRemoteGuardEnabled": guard})
            for view in (self.svc.get_overview(), self.svc._automation_view()):
                mobile = next(a for a in view["accounts"] if a["email"] == "us-mobile@example.test")
                self.assertEqual(mobile["switchGroup"], expected)

    def test_remote_guard_full_restart_is_opt_in(self) -> None:
        self.svc.set_auto_switch({"mobileRemoteGuardEnabled": True})
        self.assertFalse(self.svc.remote_status()["remotePreferFullRestart"])
        preview, release = self.svc.remote_switch(account_id="best")
        self.assertIsNone(release)
        self.assertEqual(preview["expectedSwitchMode"], "service_reload")
        self.svc.set_auto_switch({"remotePreferFullRestart": True})
        preview, _ = self.svc.remote_switch(account_id="best")
        self.assertEqual(preview["expectedSwitchMode"], "full_restart")
        res, release_id = self.svc.switch_account(account_id="us-mobile@example.test")
        self.assertEqual(res["status"], "restart_scheduled")
        self.assertEqual(res["switchMode"], "full_restart")
        self.assertEqual(res["fallbackReason"], "remote_guard_full_restart")
        self.assertIsNotNone(release_id)
        self.svc.finish_restart(release_id, go=False)

        # Turn off remotePreferFullRestart -> allows service_reload again
        self.svc.set_auto_switch({"remotePreferFullRestart": False})
        res2, release_id2 = self.svc.switch_account(account_id="us-mobile@example.test")
        self.assertEqual(res2["status"], "restart_scheduled")
        self.assertEqual(res2["switchMode"], "service_reload")
        self.assertIsNotNone(release_id2)
        self.svc.finish_restart(release_id2, go=False)

    def test_remote_status_and_two_step_remote_switch_via_agy_tools(self) -> None:
        class _BridgeProxy:
            def __init__(self, svc: AgyService) -> None:
                self.svc = svc
                self.released: list[tuple[str, bool]] = []

            def call(self, method: str, args: dict):
                raw, rel_id = self.svc.call(method, args)
                return raw, (RestartRelease("test-gen", rel_id) if rel_id else None)

            def finish_restart(self, release: RestartRelease, *, go: bool = True) -> bool:
                self.released.append((release.release_id, go))
                return self.svc.finish_restart(release.release_id, go=go)

        proxy = _BridgeProxy(self.svc)
        self.svc.set_auto_switch({"mobileRemoteGuardEnabled": True, "remoteClientMode": "mobile_app"})

        # 1. agy-remote-status returns readable text + mobileOnly filtering + zero secrets
        status_reply, rel = agy_tools.call_tool("agy-remote-status", {"mobileOnly": True}, busy=False, bridge=proxy)
        self.assertIsNone(rel)
        text = status_reply["content"][0]["text"]
        self.assertIn("active@example.test", text)
        self.assertIn("us-mobile@example.test", text)
        self.assertNotIn("cn-standby@example.test", text)
        self.assertNotIn("rt-", json.dumps(status_reply))
        self.assertEqual(status_reply["structuredContent"]["recommendedTarget"]["email"], "us-mobile@example.test")

        # 2. agy-remote-switch preview (confirm=False) does not stage a restart and warns on Enterprise
        prev_ent, rel_ent = agy_tools.call_tool(
            "agy-remote-switch", {"accountId": "corp@example.test", "confirm": False}, busy=False, bridge=proxy,
        )
        self.assertIsNone(rel_ent)
        self.assertEqual(prev_ent["structuredContent"]["status"], "preview")
        self.assertFalse(prev_ent["structuredContent"]["targetRemoteSupported"])
        self.assertIn("Gemini Enterprise", prev_ent["content"][0]["text"])

        # 3. agy-remote-switch confirm=True respects Codex busy unless forceIfCodexBusy=True
        busy_reply, rel_busy = agy_tools.call_tool(
            "agy-remote-switch", {"accountId": "best", "confirm": True}, busy=True, bridge=proxy,
        )
        self.assertIsNone(rel_busy)
        self.assertEqual(busy_reply["structuredContent"]["status"], "blocked")
        self.assertEqual(busy_reply["structuredContent"]["reason"], "deferred_codex_busy")

        # 4. agy-remote-switch confirm=True with best picks us-mobile@ under remote guard & returns mobile App guide
        ok_reply, rel_ok = agy_tools.call_tool(
            "agy-remote-switch", {"accountId": "best", "confirm": True}, busy=False, bridge=proxy,
        )
        self.assertIsNotNone(rel_ok)
        self.assertEqual(ok_reply["structuredContent"]["status"], "restart_scheduled")
        self.assertEqual(ok_reply["structuredContent"]["targetEmail"], "us-mobile@example.test")
        self.assertEqual(ok_reply["structuredContent"]["expectedSwitchMode"], "service_reload")
        self.assertEqual(ok_reply["structuredContent"]["switchMode"], "service_reload")
        self.assertIn("手机原生 App 重连步骤", ok_reply["content"][0]["text"])
        proxy.finish_restart(rel_ok, go=False)

    def test_mobile_panel_localhost_server_auth_security_and_api(self) -> None:
        class _BridgeProxy:
            def __init__(self, svc: AgyService) -> None:
                self.svc = svc

            def call(self, method: str, args: dict):
                raw, rel_id = self.svc.call(method, args)
                return raw, (RestartRelease("test-gen", rel_id) if rel_id else None)

            def finish_restart(self, release: RestartRelease, *, go: bool = True) -> bool:
                return self.svc.finish_restart(release.release_id, go=go)

        proxy = _BridgeProxy(self.svc)
        reply, rel = agy_tools.call_tool("agy-remote-status", {"openPanel": True}, busy=False, bridge=proxy)
        self.assertIsNone(rel)
        url = reply["structuredContent"]["panelUrl"]
        self.assertIsNotNone(url)
        self.assertIn(url, reply["content"][0]["text"])
        parsed = urlparse(url)
        port = parsed.port
        token = parse_qs(parsed.query)["token"][0]

        # 1. Missing/bad token -> 401
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/?token=wrong-token", headers={"Host": f"localhost:{port}"})
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 401)
        finally:
            conn.close()

        # 2. DNS rebinding Host header -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", f"/?token={token}", headers={"Host": "evil.example:80"})
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 403)
        finally:
            conn.close()

        # 3. Valid GET / -> 200 HTML with no-store & CSP
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", f"/?token={token}", headers={"Host": f"localhost:{port}"})
            resp = conn.getresponse()
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("no-store", resp.getheader("Cache-Control") or "")
            self.assertIn("AGY 移动切号台", html)
            self.assertIn("set-auto-resume-mode", html)
            self.assertIn("周额预警", html)
            self.assertNotIn("remotePreferFullRestart !== false", html)
        finally:
            conn.close()

        # 4. Authenticated /api/overview & /api/settings round-trip (zero refresh tokens leaked)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/api/overview", headers={"Host": f"localhost:{port}", "X-AGY-Token": token})
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertNotIn("rt-", body)
            ov_data = json.loads(body)
            self.assertEqual(ov_data["active"]["email"], "active@example.test")
        finally:
            conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            patch_body = json.dumps({"mobileRemoteGuardEnabled": True, "autoResumeAfterSwitch": False}).encode("utf-8")
            conn.request(
                "POST",
                "/api/settings",
                body=patch_body,
                headers={
                    "Host": f"localhost:{port}",
                    "X-AGY-Token": token,
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(resp.status, 200)
            self.assertTrue(data["mobileRemoteGuardEnabled"])
            self.assertFalse(data["autoResumeAfterSwitch"])
            self.assertFalse(data["autoSwitch"]["autoResumeAfterSwitch"])
        finally:
            conn.close()

        # 5. Mobile panel HTML renders queue toggle and /api/settings accepts autoSwitchAccountId
        self.assertIn("toggle-auto-switch", html)
        us_acc = next(a for a in ov_data["accounts"] if a["email"] == "us-mobile@example.test")
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            patch_body = json.dumps({
                "autoSwitchAccountId": us_acc["accountId"],
                "autoSwitchEnabled": False,
            }).encode("utf-8")
            conn.request(
                "POST",
                "/api/settings",
                body=patch_body,
                headers={
                    "Host": f"localhost:{port}",
                    "X-AGY-Token": token,
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(resp.status, 200)
            self.assertEqual(data["updatedAccountAutoSwitch"]["email"], "us-mobile@example.test")
            self.assertFalse(data["updatedAccountAutoSwitch"]["autoSwitchEnabled"])
        finally:
            conn.close()

        # Explicit remote_switch into manual-only account is allowed, while implicit 'best' excludes it
        status_after, _ = agy_tools.call_tool("agy-remote-status", {"mobileOnly": True}, busy=False, bridge=proxy)
        self.assertIsNone(status_after["structuredContent"]["recommendedTarget"])
        self.assertFalse(status_after["structuredContent"]["autoSwitch"]["autoResumeAfterSwitch"])
        explicit_res, explicit_rel = agy_tools.call_tool(
            "agy-remote-switch", {"accountId": "us-mobile@example.test", "confirm": True}, busy=False, bridge=proxy,
        )
        self.assertEqual(explicit_res["structuredContent"]["status"], "restart_scheduled")
        self.assertEqual(explicit_res["structuredContent"]["targetEmail"], "us-mobile@example.test")
        if explicit_rel:
            proxy.finish_restart(explicit_rel, go=False)


if __name__ == "__main__":
    unittest.main()
