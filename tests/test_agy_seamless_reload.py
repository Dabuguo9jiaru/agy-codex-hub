"""Process ownership, transactional reloads and credential identity boundaries."""

import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from codex_mcp import agy_tools
from codex_mcp.agy import launcher
from codex_mcp.agy.accounts import NativeAccountsManager
from codex_mcp.agy.credentials import (
    SystemCredentialStore, build_unified_oauth_token_topic_base64,
    build_unified_user_status_topic_base64, extract_credential_from_snapshot, inspect_cred_email,
)
from codex_mcp.agy.service import AgyService

OLD = "old@example.test"
NEW = "new@example.test"
FLAGS = ["--standalone", "--subclient_type", "hub", "--app_data_dir=antigravity"]
HOST = r"C:\Program Files\AGY\Antigravity.exe"
SERVER = r"C:\Program Files\AGY\language_server_windows_x64.exe"
SNAP = {"hostPid": 10, "hostExe": HOST, "hostStart": 10, "platform": "win32",
        "services": [{"pid": 30, "start": 30, "exe": SERVER}]}


def proc(pid, ppid, exe, *args):
    return dict(pid=pid, ppid=ppid, start=pid, exe=exe, args=list(args))


class ProcessOwnership(unittest.TestCase):
    def test_windows_command_line(self):
        argv = [SERVER, "--standalone", "--subclient_type=hub", "--app_data_dir", "antigravity",
                "--log", r"C:\Logs With Spaces\log.txt", ""]
        self.assertEqual(launcher.parse_windows_argv(subprocess.list2cmdline(argv)), argv)
        self.assertTrue(launcher.is_supervised_desktop_language_server(argv[0], argv[1:]))
        self.assertEqual(launcher.parse_windows_argv('a.exe --flag="a b"'), ["a.exe", "--flag=a b"])
        self.assertEqual(launcher.parse_windows_argv(""), [])

    def test_exact_flags_and_stem(self):
        match = launcher.is_supervised_desktop_language_server
        for exe in ("LANGUAGE_SERVER.EXE", "/bin/language_server_linux_x64", SERVER):
            self.assertTrue(match(exe, FLAGS))
        for exe in ("fake_language_server", "language_serverX.exe", "server"):
            self.assertFalse(match(exe, FLAGS))
        for bad in (FLAGS[1:], FLAGS[:-1], FLAGS + ["--headless"], FLAGS + ["--persistent_mode=true"],
                    FLAGS + ["--subclient_type=cli"], [*FLAGS[:2], "other", FLAGS[-1]]):
            self.assertFalse(match(SERVER, bad))

    def test_self_ancestry_beats_cached_host_and_filters_service_chain(self):
        rows = [
            proc(1, 0, HOST), proc(10, 0, HOST), proc(15, 1, SERVER, *FLAGS),
            proc(20, 10, HOST, "--type=utility"), proc(21, 20, "pwsh.exe"),
            proc(22, 21, "python.exe"), proc(30, 20, SERVER, *FLAGS),
            proc(31, 21, SERVER, *FLAGS), proc(32, 20, "bash", "--type=utility"),
            proc(33, 32, SERVER, *FLAGS), proc(34, 10, HOST),
            proc(35, 34, SERVER, *FLAGS), proc(36, 37, SERVER, *FLAGS),
            proc(37, 10, HOST, "--type=gpu"), proc(38, 999, SERVER, *FLAGS),
        ]
        with patch.object(launcher, "resolve_desktop_host_pid") as resolve:
            result = launcher.capture_supervised_language_servers(
                platform="win32", self_pid=22, host_pid=1, process_table=rows)
            self.assertEqual(result, SNAP)
            resolve.assert_not_called()
            resolve.return_value = 10
            result = launcher.capture_supervised_language_servers(
                platform="win32", self_pid=90, process_table=rows)
            self.assertEqual(result, SNAP)
            self.assertFalse(resolve.call_args.kwargs["use_cache"])

    def test_helper_requires_type_and_ordered_start(self):
        rows = [proc(10, 0, "Antigravity"), proc(20, 10, "Antigravity Helper (Renderer)", "--type=renderer"),
                proc(30, 20, "language_server", *FLAGS)]
        def capture():
            return launcher.capture_supervised_language_servers(
                host_pid=10, self_pid=99, platform="darwin", process_table=rows)
        self.assertEqual(capture()["services"][0]["pid"], 30)
        rows[1]["start"] = 31
        self.assertIsNone(capture())
        rows[1].update(start=20, args=[])
        self.assertIsNone(capture())


class WorkerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "launchers"
        self.args = dict(state_dir=tmp.name, host_snapshot=SNAP, platform="win32", tx_id="tx")

    def test_staging_and_breakaway(self):
        for tx in ("first", "second"):
            result = launcher.reload_desktop_service(**{**self.args, "tx_id": tx}, test_dry_run=True)
            self.assertTrue(result["dryRun"])
            job = json.loads((self.root / f"agy-reload-job-{tx}.json").read_text("utf-8"))
            self.assertEqual(job["hostSnapshot"], SNAP)
            self.assertEqual(job["txId"], tx)
        worker = self.root / "agy-reload-worker.py"
        compile(worker.read_text("utf-8"), str(worker), "exec")
        spawn = Mock(side_effect=OSError("job"))
        result = launcher.reload_desktop_service(**self.args, popen_fn=spawn)
        self.assertEqual(result, {"ok": False, "reason": "breakaway_unavailable", "fallbackToFullRestart": True})
        spawn.assert_called_once()
        self.assertEqual(spawn.call_args.kwargs["creationflags"], 0x09000208)

    def test_status_is_transaction_scoped(self):
        launcher.reload_desktop_service(**self.args, popen_fn=Mock())
        path = self.root / "last-reload-status.json"
        path.write_text('{"txId":"tx","outcome":"reloaded"}', encoding="utf-8")
        self.assertIsNone(launcher.read_reload_status(self.args["state_dir"], "other"))
        self.assertEqual(launcher.read_reload_status(self.args["state_dir"], "tx")["outcome"], "reloaded")

    def test_reused_pid_never_terminated(self):
        with (patch.object(launcher.sys, "platform", "win32"),
              patch.object(launcher, "_win_process") as opened,
              patch.object(launcher.ctypes, "windll", create=True) as win):
            opened.return_value.__enter__.return_value = (123, 31, SERVER)
            self.assertFalse(launcher._check_process(SNAP["services"][0], terminate=True))
            win.kernel32.TerminateProcess.assert_not_called()
            opened.return_value.__enter__.return_value = (123, 30, SERVER)
            win.kernel32.WaitForSingleObject.return_value = 0
            self.assertTrue(launcher._check_process(SNAP["services"][0], terminate=True))
            win.kernel32.TerminateProcess.assert_called_once_with(123, 1)


def jwt(**claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{payload}.sig"


class CredentialTests(unittest.TestCase):
    def test_identity_states_and_reader_rejection(self):
        valid = ("valid", OLD)
        self.assertEqual(inspect_cred_email({}), ("absent", ""))
        self.assertEqual(inspect_cred_email({"id_token": "", "id_token_email": OLD}), valid)
        self.assertEqual(inspect_cred_email({"id_token": jwt(email=OLD.upper()), "id_token_email": OLD}), valid)
        with tempfile.TemporaryDirectory() as tmp:
            store = SystemCredentialStore(home_dir=tmp, disable_os_keyring=True)
            for token in ("malformed", "a.@@.s", "a.b", "a.b.c.d", 12345, jwt(name="unknown"), jwt(email="invalid"),
                          jwt(email=OLD, email_verified=False), jwt(email=OLD, email_verified="false"), jwt(email=NEW)):
                cred = {"id_token": token, "id_token_email": OLD, "token": {"refresh_token": "test"}}
                self.assertEqual(inspect_cred_email(cred), ("invalid", ""))
                self.assertIsNone(extract_credential_from_snapshot({"classicCred": cred}, OLD))
                with patch.object(store, "read_os_credential_slot", return_value=cred):
                    self.assertIsNone(store.read_active_credential(expected_email=OLD))
                if isinstance(token, str):
                    rows = {
                        "antigravityUnifiedStateSync.userStatus": build_unified_user_status_topic_base64(email=OLD),
                        "antigravityUnifiedStateSync.oauthToken": build_unified_oauth_token_topic_base64(
                            access_token="access", refresh_token="test", expiry_seconds=1000, id_token=token),
                    }
                    self.assertIsNone(extract_credential_from_snapshot({"desktopDbRows": rows}, OLD))


class SwitchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 1_000_000
        self.host_email = OLD
        self.cred = Mock(spec=SystemCredentialStore)
        self.cred.get_paths.return_value = {"desktopDbExists": False, "googleAccountsPath": self.root / "ga"}
        self.cred.read_active_credential.return_value = None
        self.cred.capture_snapshot.return_value = {}
        self.cred.apply_credential.return_value = self.cred.restore_snapshot.return_value = {"ok": True}
        self.manager = NativeAccountsManager(
            data_dir=self.root, credential_store=self.cred, disable_legacy_migration=True,
            connect_host_fn=Mock(), get_host_pid_fn=lambda: 10, now_ms_fn=lambda: self.now,
        )
        store = self.manager._load_store()
        store.update(activeAccountEmail=OLD, settings={"directBackupQueryEnabled": False},
                     accounts={e: {"email": e, "credential": {"refreshToken": e}} for e in (OLD, NEW)})
        self.manager._save_store(store)
        self.service = AgyService(
            data_dir=self.root, accounts_manager=self.manager, now_ms_fn=lambda: self.now,
            resolve_executable_fn=lambda: "antigravity", get_host_pid_fn=lambda _: 10,
            capture_services_fn=Mock(return_value=SNAP), reload_service_fn=Mock(return_value={"ok": True}),
            relaunch_fn=Mock(return_value={"ok": True}),
        )
        self.addCleanup(self.service.close)
        host = patch("codex_mcp.agy.accounts.fetch_host_user_status", side_effect=lambda _: {"email": self.host_email})
        host.start()
        self.addCleanup(host.stop)
        live = patch("codex_mcp.agy.accounts.capture_supervised_language_servers", return_value=SNAP)
        self.live = live.start()
        self.addCleanup(live.stop)

    def stage(self, mode="service_reload"):
        result, release = self.service.switch_account(account_id=NEW)
        self.assertEqual(result["status"], "restart_scheduled")
        self.assertEqual(result["switchMode"], mode)
        return result, release

    def last(self):
        return self.manager._load_store()["switchStatus"]["lastResult"]

    def report(self, outcome="reloaded", new=None):
        path = self.root / "launchers" / "last-reload-status.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"txId": self.last()["txId"], "outcome": outcome, "newServicePids": new,
                                    "replacedAtMs": self.now}), encoding="utf-8")

    def test_cooldown_is_commit_only_and_independent_of_result(self):
        self.assertTrue(self.manager.get_seamless_reload_enabled())
        _, release = self.stage()
        self.service.finish_restart(release, go=False)
        self.assertFalse(self.manager.is_seamless_reload_in_cooldown())
        _, release = self.stage()
        self.assertTrue(self.service.finish_restart(release))
        self.manager.dismiss_switch_notice()
        self.now += 59_999
        self.assertTrue(self.manager.is_seamless_reload_in_cooldown())
        self.now += 1
        self.assertFalse(self.manager.is_seamless_reload_in_cooldown())

    def test_cooldown_checked_again_under_switch_lock(self):
        self.service._capture_services.side_effect = lambda **_: self.manager.record_seamless_reload_attempt() or SNAP
        result, release = self.stage("full_restart")
        self.assertEqual(result["fallbackReason"], "cooldown")
        self.assertTrue(self.service.finish_restart(release))
        self.service._reload_service.assert_not_called()
        self.service._relaunch.assert_called_once()

    def test_breakaway_failure_falls_back(self):
        self.service._reload_service.return_value = {
            "ok": False, "reason": "breakaway_unavailable", "fallbackToFullRestart": True}
        _, release = self.stage()
        self.assertTrue(self.service.finish_restart(release))
        self.service._relaunch.assert_called_once()
        self.assertEqual(self.last()["switchMode"], "full_restart")
        self.assertEqual(self.last()["fallbackReason"], "breakaway_unavailable")
        self.assertFalse(self.manager.is_seamless_reload_in_cooldown())

    def test_missing_ready_compensates_once(self):
        self.service._reload_service = launcher.reload_desktop_service
        with patch("codex_mcp.agy.service.sys.platform", "win32"):
            _, release = self.stage()
        with (patch.object(subprocess, "Popen") as spawn,
              patch.object(launcher.time, "monotonic", side_effect=[0, 2])):
            spawn.return_value.poll.return_value = None
            self.assertFalse(self.service.finish_restart(release))
            self.assertFalse(self.service.finish_restart(release))
            spawn.return_value.terminate.assert_called_once()
        self.assertEqual(self.last()["reason"], "worker_stage_failed")
        self.cred.restore_snapshot.assert_called_once_with({})
        self.assertFalse(self.manager.is_seamless_reload_in_cooldown())

    def test_target_email_requires_fresh_pid(self):
        _, release = self.stage()
        self.service.finish_restart(release)
        self.host_email = NEW
        for pids in ([], [30]):
            self.report(new=pids)
            self.assertTrue(self.manager.detect_current_active_account()["restartPending"])
        self.live.return_value = {**SNAP, "services": [{"pid": 31}]}
        self.assertEqual(self.manager.detect_current_active_account()["email"], NEW)
        self.assertTrue(self.last()["verifiedEffective"])

    def test_wrong_account_grace_starts_at_replacement(self):
        _, release = self.stage()
        self.service.finish_restart(release)
        self.now += 30_000
        self.report(new=[31])
        self.host_email = "wrong@example.test"
        self.now += 24_999
        self.assertTrue(self.manager.detect_current_active_account()["restartPending"])
        self.now += 1
        self.assertEqual(self.manager.detect_current_active_account()["email"], OLD)
        self.assertEqual(self.last()["reason"], "switch_wrong_account")
        self.assertEqual(self.manager.get_overview_state()["activeAccountEmail"], OLD)

    def test_timeout_never_rehydrates_target(self):
        _, release = self.stage()
        self.service.finish_restart(release)
        self.host_email = ""
        self.cred.read_active_credential.return_value = {"id_token_email": NEW}
        self.now += 120_000
        self.assertEqual(self.manager.detect_current_active_account()["email"], OLD)
        self.assertEqual(self.last()["reason"], "switch_verify_timeout")
        self.assertIsNone(self.manager._os_cred_cache[1])
        self.assertEqual(self.manager.get_overview_state()["activeAccountEmail"], OLD)

    def test_worker_fallback_changes_effective_mode(self):
        _, release = self.stage()
        self.service.finish_restart(release)
        self.report("fallback_full_restart", [])
        self.host_email = NEW
        self.manager.detect_current_active_account()
        self.assertEqual(self.last()["switchMode"], "full_restart")
        self.assertTrue(self.last()["verifiedEffective"])

    def test_contract_projection(self):
        def project(method, data):
            return agy_tools._project(method, data, {}, False, None)
        args = {"seamlessReloadEnabled": False}
        config = project("set_auto_switch", self.service.set_auto_switch(args))
        self.assertFalse(config["seamlessReloadEnabled"])
        result, release = self.stage("full_restart")
        self.assertEqual(project("switch_account", result)["fallbackReason"], "disabled")
        view = project("get_overview", self.service.get_overview())
        self.assertFalse(view["seamlessReloadEnabled"])
        self.assertEqual(view["switchState"]["switchMode"], "full_restart")
        self.assertEqual(view["switchState"]["fallbackReason"], "disabled")
        self.assertIsNone(project("switch_account", {**result, "switchMode": "private"})["switchMode"])
        self.service.finish_restart(release, go=False)

    def test_invalid_jwt_rejected_on_enroll_and_switch(self):
        bad = self.manager.enroll_oauth_account(
            email=NEW, refresh_token="rt", id_token=jwt(email=OLD),
        )
        self.assertEqual(bad, {"ok": False, "reason": "auth_invalid"})
        store = self.manager._load_store()
        store["accounts"][NEW]["credential"]["idToken"] = jwt(email=NEW, email_verified="false")
        self.manager._save_store(store)
        res, rel = self.service.switch_account(account_id=NEW)
        self.assertEqual(res["status"], "blocked")
        self.assertEqual(res["reason"], "target_auth_invalid")
        self.assertIsNone(rel)

    def test_mcp_pid_change_alone_never_verifies_service_reload(self):
        _, release = self.stage()
        self.service.finish_restart(release)
        store = self.manager._load_store()
        store["switchStatus"]["lastResult"]["pid"] = os.getpid() + 99999
        self.manager._save_store(store)
        self.host_email = NEW
        self.assertTrue(self.manager.detect_current_active_account()["restartPending"])
