from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import run_server
from codex_mcp import CodexAppServerClient, agy_bridge
from codex_mcp.agy_bridge import AgyBridge


AGY_SOURCE = Path(agy_bridge.__file__).with_name("agy")
VIEWER_FIXTURE = Path(__file__).parent / "agy" / "fixtures" / "viewer"


def supported_node_on_path():
    try:
        with mock.patch.dict(os.environ, {"CODEX_AGY_NODE": ""}):
            agy_bridge._resolve_node()
    except agy_bridge.BridgeUnavailable:
        return False
    return True


def message(tool, **args):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": f"codex_app_agy_{tool}", "arguments": args,
    }}


class TestAvailability(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.bridge = AgyBridge(lambda: False, data_dir=Path(self.temp.name))
        self.addCleanup(self.bridge.close)
        self.client = mock.Mock()
        self.client.has_active_codex_work.return_value = True

    def test_claim_owner_dual_lock_exclusion_rollback_and_release(self):
        data_dir = Path(self.temp.name)

        def acquire_raw_lock(filename):
            handle = (data_dir / filename).open("a+b")
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BaseException:
                handle.close()
                raise
            return handle

        # 1. Holding primary lock alone rejects _claim_owner.
        with acquire_raw_lock("codex-mcp-owner.lock"):
            with self.assertRaisesRegex(agy_bridge.BridgeUnavailable, "^duplicate_owner$"):
                agy_bridge._claim_owner(data_dir).close()

        # 2. Holding legacy lock rejects _claim_owner AND immediately releases primary lock.
        with acquire_raw_lock("codex-dev-owner.lock"):
            with self.assertRaisesRegex(agy_bridge.BridgeUnavailable, "^duplicate_owner$"):
                agy_bridge._claim_owner(data_dir).close()
            # Primary lock must have been rolled back cleanly.
            with acquire_raw_lock("codex-mcp-owner.lock"):
                pass

        # 3. Normal claim acquires both locks and close() releases both independently.
        owner = agy_bridge._claim_owner(data_dir)
        owner.close()
        with acquire_raw_lock("codex-mcp-owner.lock"):
            pass
        with acquire_raw_lock("codex-dev-owner.lock"):
            pass

    def assert_unavailable(self, reason):
        response = run_server.handle_message(
            self.client, message("overview", includeAutoSwitch=True), agy_bridge=self.bridge,
        )["structuredContent"]
        self.assertFalse(response["available"])
        self.assertFalse(response["viewerAvailable"])
        self.assertEqual(response["unavailableReason"], reason)
        self.assertEqual(response["viewerError"], reason)
        self.assertEqual(response["accounts"], [])
        self.assertEqual(response["active"], {"email": None, "source": "none"})
        self.assertEqual(response["switchState"], {
            "status": "idle", "targetEmail": None, "rollback": "not_needed", "messageCode": None,
        })
        self.assertFalse(response["directBackupQueryEnabled"])
        self.assertTrue(response["codexBusy"])
        self.assertEqual(response["autoSwitch"]["reasonCode"], reason)
        self.assertEqual(run_server.handle_message(self.client, {"method": "ping"}), {})

    @mock.patch.dict(os.environ, {"CODEX_AGY_SWITCHER": "on", "CODEX_AGY_NODE": "my-node.exe"})
    @mock.patch.object(agy_bridge.shutil, "which", return_value=None)
    def test_missing_node(self, which):
        self.assert_unavailable("node_not_found")
        which.assert_called_once_with("my-node.exe")

    @mock.patch.dict(os.environ, {"CODEX_AGY_SWITCHER": "on", "CODEX_AGY_NODE": ""})
    @mock.patch.object(agy_bridge.shutil, "which", return_value="node")
    @mock.patch.object(agy_bridge, "run_noninteractive")
    def test_unsupported_node(self, run, which):
        run.return_value = subprocess.CompletedProcess(["node", "--version"], 0, stdout="v22.3.99\n")
        self.assert_unavailable("node_version_unsupported")
        which.assert_called_once_with("node")
        self.assertEqual(run.call_args.args[0], ["node", "--version"])

    @mock.patch.dict(os.environ, {"CODEX_AGY_SWITCHER": " OFF "})
    @mock.patch.object(agy_bridge.shutil, "which")
    def test_disabled_by_env(self, which):
        self.bridge.start_background()
        self.assert_unavailable("disabled_by_env")
        which.assert_not_called()

    def test_codex_busy_checks_jobs_and_turns(self):
        client = CodexAppServerClient()
        self.addCleanup(client.shutdown)
        self.assertFalse(client.has_active_codex_work())
        job = client.job_manager.create_job("codex_run_task")
        self.assertTrue(client.has_active_codex_work())
        client.job_manager.complete(job, {})
        self.assertFalse(client.has_active_codex_work())
        with client._state_lock:
            client._in_flight_turns = 1
        self.assertTrue(client.has_active_codex_work())

    def test_bridge_restart_reservation_blocks_jobs_and_cleans_up_on_release_and_disconnect(self):
        client = CodexAppServerClient()
        self.addCleanup(client.shutdown)
        busy = mock.Mock(return_value=True)
        proc = SimpleNamespace(stdin=io.StringIO(), stdout=None)
        with (
            mock.patch.object(agy_bridge.subprocess, "Popen", return_value=proc),
            mock.patch.object(agy_bridge.threading, "Thread"),
        ):
            connection = agy_bridge._Connection(
                "node", Path(self.temp.name), busy, client.reserve_agy_restart_window, client.release_agy_restart_window,
            )

        def messages():
            def message(method, check_id, **fields):
                return json.dumps({"method": method, "generation": connection.generation, "checkId": check_id, **fields})

            yield message("codex_busy_query", "commit", reserve=True)
            yield message("codex_restart_release", "wrong-token")
            with self.assertRaisesRegex(RuntimeError, "AGY Desktop restart"):
                client.run_with_handoff("codex_ask", lambda: {}, handoff_sec=0)
            yield message("codex_restart_release", "commit")
            client._admit_job(client.get_prefs())
            yield message("codex_busy_query", "disconnect", reserve=True)
            with self.assertRaisesRegex(RuntimeError, "AGY Desktop restart"):
                client._admit_job(client.get_prefs())

        proc.stdout = messages()
        connection._read()
        replies = [json.loads(line) for line in proc.stdin.getvalue().splitlines()]
        self.assertEqual([(reply["checkId"], reply["codexBusy"]) for reply in replies], [
            ("commit", False), ("disconnect", False),
        ])
        busy.assert_not_called()
        self.assertEqual(client.run_with_handoff("codex_ask", lambda: {"text": "ok"}, handoff_sec=0), {"text": "ok"})

    def test_projection_drops_raw_errors_oauth_paths_and_private_release_fields(self):
        sidecar = mock.Mock()
        sidecar.call.return_value = ({
            "viewerAvailable": True, "viewerError": "C:\\private\\viewer.js", "releaseId": "private-release",
            "active": {"email": "ok@example.test", "source": "host_live", "oauth": "OAuth-secret"},
            "accounts": [{
                "accountId": "backup", "email": "backup@example.test", "name": "ya29.private",
                "tierLabel": "/home/private/viewer.js", "credential": {"refreshToken": "OAuth-secret"},
                "pools": [{
                    "poolKey": "shared_gemini_main", "label": "private-label", "weekly": {
                        "remainingPct": 83, "resetAtMs": 123, "isResetPassed": False, "error": "secret-stack",
                    },
                }],
            }],
            "switchState": {"status": "failed", "messageCode": "secret-stack"},
            "autoSwitch": {"reasonCode": "OAuth-secret", "nextCandidate": {"email": "path/evil@test.dev"}},
        }, None)
        reply = run_server.handle_message(self.client, message("overview", includeAutoSwitch=True), agy_bridge=sidecar)
        data = reply["structuredContent"]
        for secret in ("releaseId", "private-release", "OAuth-secret", "private", "ya29", "secret-stack", "credential"):
            self.assertNotIn(secret, json.dumps(reply))
        self.assertEqual(data["accounts"][0]["pools"][0]["label"], "Gemini")
        self.assertEqual(data["accounts"][0]["pools"][0]["weekly"]["remainingPct"], 83)
        self.assertIsNone(data["switchState"]["messageCode"])
        self.assertIsNone(data["autoSwitch"]["reasonCode"])
        sidecar.call.return_value = ({
            "status": "already_active", "targetEmail": "ok@example.test",
            "handoffUrl": "https://accounts.google.com/AccountChooser?access_token=OAuth-secret",
        }, None)
        reply = run_server.handle_message(self.client, message("switch_account", accountId="backup"), agy_bridge=sidecar)
        self.assertIsNone(reply["structuredContent"]["handoffUrl"])
        self.assertNotIn("OAuth-secret", json.dumps(reply))

    def test_offload_advice_projection_is_closed_and_sanitized(self):
        sidecar = mock.Mock()
        sidecar.call.return_value = ({
            "viewerAvailable": True,
            "offloadAdvice": {
                "status": "low_no_standby", "geminiFiveHourPct": 12.5, "geminiWeeklyPct": 143,
                "hasEligibleStandby": "true", "secondaryPoolUsable": True,
                "recommendedStrategy": "codex_first", "diagnostic": "secret-path",
            },
        }, None)
        reply = run_server.handle_message(self.client, message("overview"), agy_bridge=sidecar)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"], {
            "status": "low_no_standby", "geminiFiveHourPct": 12.5, "geminiWeeklyPct": 100,
            "hasEligibleStandby": False, "secondaryPoolUsable": True, "recommendedStrategy": "codex_first",
        })
        sidecar.call.return_value[0]["offloadAdvice"].update(
            status="secret-status", geminiFiveHourPct=float("nan"), geminiWeeklyPct=True,
            recommendedStrategy="secret-strategy", secondaryPoolUsable=1,
        )
        reply = run_server.handle_message(self.client, message("overview"), agy_bridge=sidecar)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"], {
            "status": "unknown", "geminiFiveHourPct": None, "geminiWeeklyPct": None,
            "hasEligibleStandby": False, "secondaryPoolUsable": False, "recommendedStrategy": None,
        })

    def test_refresh_quota_never_echoes_an_unverified_account_id(self):
        sidecar = mock.Mock()
        opaque = "nYm6SEpR2v5sFMN0VKM.eV8-HbQqRO1aMhJ_f3nD"
        for result, bridge in (
            ({"status": "failed", "reason": "account_not_found", "accountId": opaque}, sidecar),
            ({"status": "blocked", "accountId": opaque}, sidecar),
            ({}, None),
        ):
            with self.subTest(status=result.get("status", "unavailable")):
                sidecar.call.return_value = result, None
                reply = run_server.handle_message(
                    self.client, message("refresh_quota", accountId=opaque), agy_bridge=bridge,
                )
                self.assertEqual(reply["structuredContent"]["accountId"], "")
                self.assertNotIn(opaque, json.dumps(reply))

    def test_refresh_quota_uses_only_a_verified_and_sanitized_returned_account_id(self):
        sidecar = mock.Mock()
        for account_id in ("acct_1234", "sk-secret", "1//secret", "ya29.secret", "eyJpayload", "x" * 65):
            with self.subTest(account_id=account_id):
                sidecar.call.return_value = ({
                    "status": "updated", "accountId": account_id,
                    "account": {"accountId": account_id, "email": "saved@example.test"},
                }, None)
                reply = run_server.handle_message(
                    self.client, message("refresh_quota", accountId=account_id), agy_bridge=sidecar,
                )
                expected = "acct_1234" if account_id == "acct_1234" else ""
                self.assertEqual(reply["structuredContent"]["accountId"], expected)
                if not expected:
                    self.assertNotIn(account_id, json.dumps(reply))


@unittest.skipUnless(supported_node_on_path(), "Node >= 22.4.0 is required for fixture integration tests")
class TestSidecar(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.data = self.directory / "data"
        self.log = self.directory / "events.log"
        self.log.touch()
        settings = mock.patch.dict(os.environ, {
            "CODEX_AGY_SWITCHER": "on", "CODEX_AGY_NODE": "",
            "AGY_CONTEXT_VIEWER_DIR": str(VIEWER_FIXTURE.resolve()),
            "AGY_SWITCHER_RESTART_DELAY_MS": "0", "AGY_SWITCHER_RESTART_GO_TIMEOUT_MS": "5000",
            "SWITCHER_TEST_LOG": str(self.log), "SWITCHER_TEST_MODE": "normal",
        })
        settings.start()
        self.addCleanup(settings.stop)
        self.busy = threading.Event()
        self.client = mock.Mock()
        self.client.has_active_codex_work.side_effect = self.busy.is_set
        self.bridge = AgyBridge(self.client.has_active_codex_work, data_dir=self.data)
        self.addCleanup(self.bridge.close)

    def events(self):
        return [json.loads(line)["event"] for line in self.log.read_text(encoding="utf-8").splitlines()]

    def eventually(self, predicate):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.02)
        self.assertTrue(predicate())

    def overview(self, bridge=None):
        return run_server.handle_message(
            self.client, message("overview", includeAutoSwitch=True), agy_bridge=bridge or self.bridge,
        )["structuredContent"]

    def assert_unconfirmed_abort(self, bridge=None):
        self.assertEqual(self.overview(bridge)["switchState"], {
            "status": "failed", "targetEmail": "backup+test@example.test",
            "rollback": "unconfirmed", "messageCode": "switch_aborted",
        })
        blocked = run_server.handle_message(
            self.client, message("switch_account", accountId="first"), agy_bridge=bridge or self.bridge,
        )["structuredContent"]
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["reason"], "switch_aborted")
        self.assertEqual(blocked["rollback"], "unconfirmed")

    def test_missing_viewer_returns_valid_overview(self):
        module = self.directory / "project" / "codex_mcp" / "agy_bridge.py"
        shutil.copytree(AGY_SOURCE, module.with_name("agy"))
        with mock.patch.object(agy_bridge, "__file__", str(module)), mock.patch.dict(os.environ, {
            "USERPROFILE": str(self.directory), "HOME": str(self.directory),
        }):
            del os.environ["AGY_CONTEXT_VIEWER_DIR"]
            view = self.overview()
        self.assertFalse(view["available"])
        self.assertFalse(view["viewerAvailable"])
        self.assertEqual(view["unavailableReason"], "viewer_not_found")
        self.assertEqual(view["viewerError"], "viewer_not_found")
        self.assertEqual(view["accounts"], [])
        self.assertEqual(view["active"], {"email": None, "source": "none"})
        self.assertEqual(view["switchState"]["status"], "idle")

    def test_profile_owner_lock_released_on_shutdown(self):
        peer = AgyBridge(self.busy.is_set, data_dir=self.data)
        self.addCleanup(peer.close)
        self.assertTrue(self.overview()["available"])
        self.assertEqual(self.overview(peer)["unavailableReason"], "duplicate_owner")
        self.bridge.close()
        self.assertTrue(self.overview(peer)["available"])

    def test_persisted_auto_switch_starts_in_background_and_gets_live_codex_busy_state(self):
        self.data.mkdir()
        (self.data / "switcher-config.json").write_text('{"enabled": true}', encoding="utf-8")
        self.busy.set()
        with mock.patch.dict(os.environ, {"SWITCHER_TEST_MODE": "auto-switch"}):
            self.bridge.start_background()
            self.eventually(lambda: self.client.has_active_codex_work.call_count > 0)
        view = self.overview()
        self.assertTrue(view["codexBusy"])
        self.assertTrue(view["autoSwitch"]["enabled"])
        self.assertEqual(view["autoSwitch"]["reasonCode"], "deferred_codex_busy")
        self.assertEqual(self.events(), [])
        connection = self.bridge._connection
        self.bridge.close()
        self.assertEqual(connection.proc.poll(), 0)
        self.assertFalse(self.bridge._background.is_alive())

    def test_response_flush_precedes_go_and_released_worker_survives_shutdown(self):
        flush_entered = threading.Event()
        flush_gate = threading.Event()

        class HeldFlush(io.BytesIO):
            def write(self, data):
                return super().write(data[:max(1, len(data) // 2)])

            def flush(self):
                flush_entered.set()
                if not flush_gate.wait(10):
                    raise AssertionError("flush gate timed out")

        output = HeldFlush()
        finish_restart = self.bridge.finish_restart

        def check_lock_and_finish(release, *, go):
            self.assertTrue(run_server._STDOUT_LOCK.acquire(blocking=False))
            run_server._STDOUT_LOCK.release()
            return finish_restart(release, go=go)

        with (
            mock.patch.dict(os.environ, {"AGY_SWITCHER_RESTART_DELAY_MS": "1500"}),
            mock.patch.object(run_server.sys, "stdout", SimpleNamespace(buffer=output)),
            mock.patch.object(self.bridge, "finish_restart", side_effect=check_lock_and_finish) as finish,
            ThreadPoolExecutor(max_workers=1) as threads,
        ):
            future = threads.submit(
                run_server._dispatch_request, self.client, message("switch_account", accountId="backup"),
                None, self.bridge,
            )
            try:
                self.assertTrue(flush_entered.wait(8))
                self.assertEqual(self.events(), ["switch-called", "worker-ready"])
                finish.assert_not_called()
                reply = json.loads(output.getvalue())
                self.assertEqual(reply["result"]["structuredContent"]["status"], "restart_scheduled")
                self.assertNotIn("releaseId", json.dumps(reply))
            finally:
                flush_gate.set()
            future.result(timeout=8)
            finish.assert_called_once()
            self.assertTrue(finish.call_args.kwargs["go"])
            self.assertNotIn(finish.call_args.args[0].release_id, json.dumps(reply))
            self.bridge.close()
        self.eventually(lambda: "mock-relaunch" in self.events())
        self.assertEqual(self.events(), ["switch-called", "worker-ready", "worker-received-go", "mock-relaunch"])

    def test_broken_stdout_aborts_worker(self):
        output = io.BytesIO()
        with (
            mock.patch.object(output, "flush", side_effect=BrokenPipeError),
            mock.patch.object(run_server.sys, "stdout", SimpleNamespace(buffer=output)),
            mock.patch.object(self.bridge, "finish_restart", wraps=self.bridge.finish_restart) as finish,
        ):
            with self.assertRaises(BrokenPipeError):
                run_server._dispatch_request(
                    self.client, message("switch_account", accountId="backup"), agy_bridge=self.bridge,
                )
        finish.assert_called_once()
        self.assertFalse(finish.call_args.kwargs["go"])
        self.assertFalse(self.bridge.finish_restart(finish.call_args.args[0], go=True))
        self.assert_unconfirmed_abort()
        self.bridge.close()
        self.assertEqual(self.events(), ["switch-called", "worker-ready"])

    def test_shutdown_aborts_an_unreleased_restart(self):
        result, release = self.bridge.call("switch_account", {"accountId": "backup"})
        self.assertEqual(result["status"], "restart_scheduled")
        self.assertIsNotNone(release)
        self.assertNotIn("releaseId", result)
        connection = self.bridge._connection
        self.bridge.close()
        self.assertEqual(connection.proc.poll(), 0)
        self.assertFalse(self.bridge.finish_restart(release, go=True))
        reopened = AgyBridge(self.busy.is_set, data_dir=self.data)
        self.addCleanup(reopened.close)
        self.assert_unconfirmed_abort(reopened)
        self.assertEqual(self.events(), ["switch-called", "worker-ready"])
