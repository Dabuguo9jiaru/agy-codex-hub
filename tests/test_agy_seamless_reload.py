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
from codex_mcp.agy.host_api import LocalHostClient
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

    def test_commit_veto_restores_credentials_before_staging_worker(self):
        veto = Mock(return_value=False)
        result, release = self.service._perform_switch(NEW, trigger="auto", on_commit=veto)
        veto.assert_called_once()
        self.assertTrue(veto.call_args.args[0])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["rollback"], "reported_restored")
        self.assertIsNone(release)
        self.assertFalse(self.service._staged_restarts)
        self.cred.restore_snapshot.assert_called_once_with({})
        self.service._reload_service.assert_not_called()
        self.service._relaunch.assert_not_called()

    def test_commit_accepts_legacy_callback_without_retrying_internal_type_error(self):
        calls = []

        def broken(tx_id=None):
            calls.append(tx_id)
            raise TypeError("inside commit")

        result, release = self.service._perform_switch(NEW, trigger="auto", on_commit=broken)
        self.assertEqual(result["rollback"], "reported_restored")
        self.assertIsNone(release)
        self.assertEqual(len(calls), 1)
        result, release = self.service._perform_switch(NEW, trigger="auto", on_commit=lambda: True)
        self.assertEqual(result["status"], "restart_scheduled")
        self.service.finish_restart(release, go=False)

    def test_pending_verification_bypasses_sidecar_only_for_default_connector(self):
        _, release = self.stage()
        self.service.finish_restart(release)
        self.manager.detect_current_active_account()
        self.manager._connect_host.assert_called_with()
        with patch("codex_mcp.agy.accounts.connect_local_host") as connect:
            self.manager._connect_host = connect
            self.manager.detect_current_active_account()
            connect.assert_called_once_with(allow_env=False)

    def config(self):
        return json.loads((self.root / "switcher-config.json").read_text("utf-8"))

    def quota_switch(self, *, resume=True, worker_ok=True):
        self.now = 1_800_000_000_000
        store = self.manager._load_store()
        for email, rec in store["accounts"].items():
            rec["lastQuotaUpdatedAtMs"] = self.now
            rec["quotaSnapshot"] = {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                {"windowKey": "5h", "remainingPct": 0 if email == OLD else 80, "resetAtMs": self.now + 3600_000},
                {"windowKey": "weekly", "remainingPct": 60, "resetAtMs": self.now + 86400_000},
            ]}]}
        self.manager._save_store(store)
        self.source = dict(id="source", title="任务", projectId="proj", environmentId="env", updateTime="t1")
        self.creates = []
        self.worker_pending = []

        def post(origin, path, body, csrf, timeout):
            if path.endswith("/GetUserStatus"):
                return {"userStatus": {"email": self.host_email}}
            if path.endswith("/GetAllCascadeTrajectories"):
                return {"trajectorySummaries": {"source": {"status": "ERROR", "lastModifiedMs": self.now,
                                                           "model": "GEMINI_2_5_FLASH_LITE"}}}
            if path.endswith("/GetCascadeTrajectorySteps"):
                return {"steps": [{"userInput": {"text": "x" * 450}},
                                  {"timestamp": self.now, "errorMessage": {"error": "RESOURCE_EXHAUSTED"}}]}
            if path.endswith("/GetConversation"):
                return {"conversation": self.source}
            if path.endswith("/CreateConversation"):
                self.creates.append((body, self.config()["pendingAutoResume"]))
                return {"conversation": {"id": "new-chat"}}
            raise AssertionError(path)

        def worker(**kwargs):
            self.worker_pending.append((kwargs["tx_id"], self.config()["pendingAutoResume"]))
            return {"ok": worker_ok}

        self.client = LocalHostClient("http://127.0.0.1:1", "t", post_fn=post)
        self.service._connect_host = lambda: self.client
        self.service._reload_service.side_effect = worker
        ctrl = self.service.auto_switch
        with patch.object(ctrl, "start"):
            self.service.set_auto_switch({"enabled": True, **({} if resume else {"autoResumeAfterSwitch": False})})
        ctrl.evaluate_once()
        self.assertFalse(self.worker_pending)
        ctrl.evaluate_once()
        self.assertEqual(len(self.worker_pending), 1)

    def test_real_quota_switch_resumes_once_after_restart_during_cooldown(self):
        self.quota_switch()
        tx_id, pending = self.worker_pending[0]
        self.assertEqual(pending["txId"], self.last()["txId"])
        self.assertEqual(pending["txId"], tx_id)
        self.assertEqual(pending["sourceConversationId"], "source")
        self.assertEqual(pending["lastUserPrompt"], "x" * 400)
        self.assertEqual(pending["expiresAtMs"] - pending["createdAtMs"], 300_000)
        self.service.close()
        restarted = AgyService(data_dir=self.root, accounts_manager=self.manager, now_ms_fn=lambda: self.now,
                               connect_host_fn=lambda: self.client)
        self.addCleanup(restarted.close)
        self.host_email = NEW
        self.report(new=[31])
        self.now += 1999
        restarted.auto_switch.evaluate_once()
        self.assertTrue(self.last()["verifiedEffective"])
        self.assertFalse(self.creates)
        self.now += 1
        restarted.auto_switch.evaluate_once()
        view = restarted.get_overview(include_auto_switch=True)
        self.assertEqual(view["autoSwitch"]["status"], "cooldown")
        self.assertEqual(view["autoSwitch"]["lastAutoResume"], {
            "status": "dispatched", "sourceConversationId": "source", "resumedConversationId": "new-chat",
            "targetEmail": NEW, "atMs": self.now, "reason": None,
        })
        self.assertNotIn("pendingAutoResume", view["autoSwitch"])
        self.assertEqual(len(self.creates), 1)
        body, at_create = self.creates[0]
        self.assertIsNone(at_create)
        self.assertEqual(body["projectId"], "proj")
        self.assertEqual(body["environmentId"], "env")
        self.assertEqual(body["title"], "续跑 · 任务")
        self.assertEqual(body["tags"], ["agy-auto-resume"])
        self.assertEqual(body["model"], "flash_lite")
        prompt = body["prompt"][0]["text"]
        self.assertIn("[原对话](conversation://source)", prompt)
        self.assertIn("~/.gemini/antigravity/brain/source/.system_generated/logs/transcript.jsonl", prompt)
        self.assertIn("x" * 400, prompt)
        self.assertNotIn("x" * 401, prompt)

    def test_resume_claim_respects_live_lock_and_recovers_stale_lock(self):
        self.quota_switch()
        other = AgyService(data_dir=self.root, accounts_manager=self.manager, now_ms_fn=lambda: self.now,
                           connect_host_fn=lambda: self.client)
        self.addCleanup(other.close)
        self.host_email = NEW
        self.report(new=[31])
        self.now += 2000
        lock_path = self.root / "switcher-config.lock"
        with lock_path.open("a+b") as held:
            if os.name == "nt":
                import msvcrt

                held.seek(0)
                msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                with patch("codex_mcp.agy.auto_switch.time.sleep"):
                    self.service.get_overview()
                self.assertFalse(self.creates)
                self.assertIsNotNone(self.config()["pendingAutoResume"])
            finally:
                if os.name == "nt":
                    import msvcrt

                    held.seek(0)
                    msvcrt.locking(held.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(held, fcntl.LOCK_UN)
        other.get_overview()
        self.service.auto_switch.evaluate_once()
        self.assertEqual(len(self.creates), 1)
        self.assertIsNone(self.config()["pendingAutoResume"])

    def test_corrupt_config_update_fails_closed_without_overwriting(self):
        cfg_path = self.root / "switcher-config.json"
        corrupt = "{broken json"
        cfg_path.write_text(corrupt, encoding="utf-8")
        with self.assertRaises(RuntimeError):
            self.service.auto_switch._store.update(lambda cur: {**cur, "enabled": True})
        self.assertEqual(cfg_path.read_text(encoding="utf-8"), corrupt)

    def test_rolled_back_switch_preserves_txid_and_blocks_residual_resume(self):
        self.quota_switch(worker_ok=False)
        failed = self.last()
        self.assertFalse(failed["ok"])
        self.assertTrue(failed["txId"])
        failed_tx = failed["txId"]
        # Even after dismissing switch notice, lastFailedSwitchTxId must cancel residual pending resume.
        self.manager.dismiss_switch_notice()
        self.service.auto_switch._store.update(lambda cur: {
            **cur,
            "pendingAutoResume": {
                "txId": failed_tx,
                "sourceConversationId": "source",
                "sourceUpdateTime": self.source["updateTime"],
                "projectId": "proj",
                "environmentId": "env",
                "title": "任务",
                "lastUserPrompt": "continue",
                "model": "pro",
                "targetEmail": NEW,
                "createdAtMs": float(self.now),
                "expiresAtMs": float(self.now + 300_000),
            },
        })
        self.host_email = NEW
        self.now += 5000
        self.service.get_overview()
        self.assertFalse(self.creates)
        self.assertIsNone(self.config()["pendingAutoResume"])
        self.assertEqual(self.config()["lastAutoResume"]["status"], "cancelled")

    def test_missing_txid_pending_resume_never_bypasses_switch_verification(self):
        from codex_mcp.agy.host_api import LocalHostClient

        creates: list[dict] = []

        def post(origin, path, body, csrf, timeout):
            if path.endswith("/GetUserStatus"):
                return {"userStatus": {"email": self.host_email}}
            if path.endswith("/GetConversation"):
                return {"conversation": {"id": "source", "updateTime": "t1", "runState": "RUN_STATE_IDLE"}}
            if path.endswith("/CreateConversation"):
                creates.append(body)
                return {"conversation": {"id": "should-not-happen"}}
            return {}

        client = LocalHostClient("http://127.0.0.1:1", "t", post_fn=post)
        self.service._connect_host = lambda: client
        with patch.object(self.service.auto_switch, "start"):
            self.service.auto_switch.configure({"enabled": True, "autoResumeAfterSwitch": True})
        self.service.auto_switch._store.update(lambda cur: {
            **cur,
            "pendingAutoResume": {
                "txId": None,
                "sourceConversationId": "source",
                "sourceUpdateTime": "t1",
                "projectId": "proj",
                "environmentId": "env",
                "title": "任务",
                "lastUserPrompt": "continue",
                "model": "pro",
                "targetEmail": NEW,
                "createdAtMs": float(self.now),
                "expiresAtMs": float(self.now + 300_000),
            },
        })
        self.host_email = NEW
        self.now += 5000
        self.service.get_overview()
        self.service.auto_switch.evaluate_once()
        self.assertEqual(len(creates), 0)
        self.assertIsNone(self.config()["pendingAutoResume"])
        self.assertEqual(self.config()["lastAutoResume"]["status"], "cancelled")

    def test_remote_status_and_preview_never_dispatch_auto_resume(self):
        self.quota_switch()
        self.host_email = NEW
        self.report(new=[31])
        self.now += 2000
        # Read-only remote_status and remote_switch(confirm=False) must NOT trigger CreateConversation.
        self.service.remote_status()
        self.service.remote_switch(account_id=OLD, confirm=False)
        self.assertFalse(self.creates)
        self.assertIsNotNone(self.config()["pendingAutoResume"])
        # Dismissing switch notice after verification still preserves lastVerifiedSwitchTxId for real dispatch.
        self.manager.dismiss_switch_notice()
        self.service.auto_switch.evaluate_once()
        self.assertEqual(len(self.creates), 1)
        self.assertIsNone(self.config()["pendingAutoResume"])

    def test_auto_resume_rollback_cancels_pending_during_cooldown(self):
        self.quota_switch()
        self.now += 120_000
        self.service.auto_switch.evaluate_once()
        self.assertTrue(self.last()["rolledBack"])
        self.assertIsNone(self.config()["pendingAutoResume"])
        self.assertEqual(self.config()["lastAutoResume"]["status"], "cancelled")
        self.assertFalse(self.creates)

    def test_auto_resume_worker_failure_cancels_immediately(self):
        self.quota_switch(worker_ok=False)
        self.assertIsNone(self.config()["pendingAutoResume"])
        self.assertEqual(self.config()["lastAutoResume"]["status"], "cancelled")
        self.cred.restore_snapshot.assert_called_once_with({})

    def test_auto_resume_expiration(self):
        self.quota_switch()
        self.host_email = NEW
        self.report(new=[31])
        self.now += 300_000
        self.service.get_overview()
        self.assertEqual(self.config()["lastAutoResume"]["status"], "expired")
        self.assertIsNone(self.config()["pendingAutoResume"])
        self.assertFalse(self.creates)

    def test_auto_resume_disabled_before_switch(self):
        self.quota_switch(resume=False)
        self.assertIsNone(self.worker_pending[0][1])
        self.assertFalse(self.config()["autoResumeAfterSwitch"])

    def test_auto_resume_disabled_after_switch(self):
        self.quota_switch()
        with patch.object(self.service.auto_switch, "start"):
            self.service.set_auto_switch({"autoResumeAfterSwitch": False})
        self.assertIsNone(self.config()["pendingAutoResume"])
        self.assertEqual(self.config()["lastAutoResume"]["reason"], "disabled")

    def test_manual_switch_does_not_capture_or_resume(self):
        with patch.object(self.service.auto_switch, "start"):
            self.service.set_auto_switch({"enabled": True})
        with patch("codex_mcp.agy.service.get_conversation") as get:
            _, release = self.stage()
            self.service.finish_restart(release)
            self.host_email = NEW
            self.report(new=[31])
            self.now += 2000
            self.service.get_overview()
            get.assert_not_called()
        self.assertIsNone(self.config()["pendingAutoResume"])

    def test_capture_requires_source_version_and_maps_model(self):
        self.service._connect_host = Mock()
        with patch("codex_mcp.agy.service.get_conversation") as get:
            for source in (None, {"id": "source"}, {"updateTime": "t1"}):
                get.return_value = source
                self.assertIsNone(self.service._capture_resume_context({"cascadeId": "source"}))
            get.return_value = {"id": "source", "updateTime": "t1", "summary": "a" * 200}
            for model, expected in ((None, "pro"), ("gemini-pro", "pro"), ("gemini-flash", "flash"),
                                    ("gemini-flash-lite", "flash_lite")):
                ctx = self.service._capture_resume_context({"cascadeId": "source", "model": model})
                self.assertEqual(ctx["title"], "a" * 120)
                self.assertEqual(ctx["model"], expected)

    def test_dispatch_checks_live_target_and_skips_changed_or_running_source(self):
        pending = dict(targetEmail=NEW, sourceConversationId="source", sourceUpdateTime="t1", model="pro")
        with patch("codex_mcp.agy.service.connect_local_host") as connect:
            self.service._connect_host = connect
            client = connect.return_value
            client.rpc.return_value = {"userStatus": {"email": OLD}}
            self.assertEqual(self.service._dispatch_auto_resume(pending)["status"], "skipped")
            connect.assert_called_once_with(allow_env=False)
            client.call_product_service.assert_not_called()
            client.rpc.return_value = {"userStatus": {"email": NEW}}
            for source in (None, dict(id="source", updateTime="t2"),
                           dict(id="source", updateTime="t1", runState="RUN_STATE_RUNNING")):
                client.call_product_service.return_value = {"conversation": source}
                self.assertEqual(self.service._dispatch_auto_resume(pending),
                                 {"status": "skipped", "reason": "already_resumed_or_changed"})
            self.assertTrue(all(c.args[0].endswith("/GetConversation") for c in client.call_product_service.call_args_list))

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
        with (patch("sys.platform", "win32"),
              patch.object(subprocess, "Popen") as spawn,
              patch.object(launcher.time, "monotonic", side_effect=[0, 2])):
            _, release = self.stage()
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

    def test_nested_get_conversation_and_last_auto_resume_projection(self):
        from codex_mcp.agy.host_api import LocalHostClient, get_conversation

        nested_payload = {
            "id": "78984685-7d93-4eb8-aeed-8662cb4b7643",
            "metadata": {
                "projectId": "af1eff0a-bd9d-4647-9e7c-342b204e2f82",
                "environmentId": "env-local-1",
            },
            "annotations": {"title": "Workspace Refactoring"},
            "state": {
                "summary": "Fallback summary",
                "runState": "RUN_STATE_IDLE",
                "updateTime": "2026-12-26T19:27:48.313775600Z",
            },
        }
        client = LocalHostClient("http://127.0.0.1:57438", "csrf", post_fn=lambda *_a, **_kw: nested_payload)
        parsed = get_conversation(client, "78984685-7d93-4eb8-aeed-8662cb4b7643")
        self.assertEqual(parsed, {
            "id": "78984685-7d93-4eb8-aeed-8662cb4b7643",
            "projectId": "af1eff0a-bd9d-4647-9e7c-342b204e2f82",
            "environmentId": "env-local-1",
            "title": "Workspace Refactoring",
            "summary": "Fallback summary",
            "runState": "RUN_STATE_IDLE",
            "updateTime": "2026-12-26T19:27:48.313775600Z",
        })
        for reason in ("ttl_expired", "already_resumed_or_changed", "dispatch_failed", "target_account_mismatch"):
            projected = agy_tools._auto({
                "enabled": True,
                "autoResumeAfterSwitch": True,
                "lastAutoResume": {
                    "status": "skipped" if reason != "dispatch_failed" else "failed",
                    "sourceConversationId": "78984685-7d93-4eb8-aeed-8662cb4b7643",
                    "resumedConversationId": None,
                    "targetEmail": NEW,
                    "atMs": self.now,
                    "reason": reason,
                },
            })
            self.assertEqual(projected["lastAutoResume"]["reason"], reason)
            self.assertEqual(projected["lastAutoResume"]["sourceConversationId"], "78984685-7d93-4eb8-aeed-8662cb4b7643")
