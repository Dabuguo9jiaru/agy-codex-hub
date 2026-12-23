"""Offline tests for the managed Codex CLI and its app-only actions."""

import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import run_server
from codex_mcp import codex_runtime as runtime, discovery
from codex_mcp.client import CodexAppServerClient


class TestCodexRuntime(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.home)))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, CODEX_BIN="", CODEX_HOME=str(self.home / ".codex"),
                                     CODEX_TELEMETRY_FILE=str(self.home / "telemetry.jsonl")))
        self.root = self.home / ".codex" / "codex-runtime"
        self.scope = self.root / "node_modules" / "@openai"
        self.name = "codex.exe" if sys.platform == "win32" else "codex"
        self.exe = self.scope / "codex-platform" / "vendor" / "target" / "codex" / self.name
        self.npm = self.enterContext(patch.object(runtime, "find_npm_exe", return_value="npm"))
        self.run = self.enterContext(patch.object(runtime, "run_noninteractive"))
        self.version = Mock(return_value=subprocess.CompletedProcess([], 0, "codex-cli 1.2.3\n", ""))
        self.detect = self.enterContext(patch.object(runtime, "find_codex_exe", side_effect=FileNotFoundError))

    @staticmethod
    def executable(path, content=b"\x7fELF"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(0o755)
        return str(path)

    def install(self, cmd, *, timeout):
        if cmd[1] == "install":
            self.stage = Path(cmd[cmd.index("--prefix") + 1])
            self.assertTrue(self.stage.is_dir())
            self.assertEqual(self.stage.parent, self.root.parent)
            self.assertNotEqual(self.stage, self.root)
            self.staged_exe = self.executable(self.stage / self.exe.relative_to(self.root))
            pkg = self.stage / "node_modules" / "@openai" / "codex"
            pkg.mkdir()
            (pkg / "package.json").write_text('{"version":"1.2.3"}', encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return self.version(cmd)

    def test_existing_install_skips_npm_and_takes_precedence(self):
        self.executable(self.exe)
        existing = self.executable(self.home / self.name)
        finder = Mock(return_value=existing)
        self.run.return_value = subprocess.CompletedProcess([], 0, "codex-cli 0.99.0", "")
        result = runtime.setup_codex_runtime(explicit_exe=existing, home_dir=self.home, find_codex_fn=finder)
        finder.assert_called_once_with(existing)
        self.assertTrue(result["ok"])
        self.assertEqual(result["codex_exe"], existing)
        self.assertEqual(result["version"], "0.99.0")
        self.assertEqual(result["steps"], [{"id": "detect_existing", "status": "skipped", "detail": existing}])
        self.assertEqual(result["message"], "Codex CLI already installed.")
        self.npm.assert_not_called()
        self.run.assert_called_once_with([existing, "--version"], timeout=15)

    def test_broken_external_cli_fails_without_installing(self):
        existing = self.executable(self.home / self.name)
        self.run.return_value = subprocess.CompletedProcess([], 1, "", "bad cli")
        res = runtime.setup_codex_runtime(home_dir=self.home, find_codex_fn=lambda _: existing)
        self.assertFalse(res["ok"])
        self.assertEqual(res["steps"][-1]["id"], "verify_cli")
        self.assertEqual(res["error"], "Existing Codex CLI verification failed: bad cli")
        self.npm.assert_not_called()
        self.run.assert_called_once_with([existing, "--version"], timeout=15)

    def test_broken_managed_cli_is_reinstalled(self):
        self.executable(self.exe, b"broken")
        self.detect.side_effect = lambda _: runtime.find_managed_codex_exe(self.home)
        self.run.side_effect = self.install
        self.version.side_effect = [subprocess.CompletedProcess([], 1, "", "broken"), self.version.return_value]
        res = runtime.setup_codex_runtime(home_dir=self.home)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["codex_exe"], str(self.exe))
        self.assertEqual(self.exe.read_bytes(), b"\x7fELF")
        self.assertEqual(list(self.root.parent.iterdir()), [self.root])

    def test_windows_discovery_order_and_npm_wrapper_fallback(self):
        wrapper = self.home / "global" / "codex.cmd"
        sibling = wrapper.parent / "node_modules" / "@openai" / "codex-win32-x64" / "bin" / "codex.exe"
        explicit = self.executable(self.home / "explicit.exe")
        bat = self.executable(wrapper.with_suffix(".BAT"))
        ps1 = self.executable(wrapper.with_suffix(".ps1"))
        with (patch.object(sys, "platform", "win32"), patch.object(discovery.glob, "glob", return_value=[]),
              patch.object(discovery.shutil, "which", return_value=self.executable(wrapper)) as which):
            with self.assertRaises(FileNotFoundError):
                discovery.find_codex_exe(appx_location_fn=lambda: None)
            managed = self.executable(self.scope / "codex" / "codex.exe")
            self.assertEqual(discovery.find_codex_exe(appx_location_fn=lambda: None), managed)
            with patch.dict(os.environ, CODEX_BIN=ps1):
                self.assertEqual(discovery.find_codex_exe(bat, appx_location_fn=lambda: None), managed)
            self.executable(sibling)
            self.assertEqual(discovery.find_codex_exe(appx_location_fn=lambda: None), str(sibling))
            self.assertEqual(discovery.find_codex_exe(explicit, appx_location_fn=lambda: None), explicit)
            which.return_value = None
            self.assertEqual(discovery.find_codex_exe(bat, appx_location_fn=lambda: None), str(sibling))
            with patch.dict(os.environ, CODEX_BIN=ps1):
                self.assertEqual(discovery.find_codex_exe(appx_location_fn=lambda: None), str(sibling))
            self.assertEqual(discovery.find_codex_exe(appx_location_fn=lambda: None), managed)

    def test_ignores_wrappers_and_finds_platform_binary(self):
        for platform, package, target, name in (
            ("win32", "codex-win32-x64", "x86_64-pc-windows-msvc", "codex.exe"),
            ("darwin", "codex-darwin-arm64", "aarch64-apple-darwin", "codex"),
            ("linux", "codex-linux-x64", "x86_64-unknown-linux-musl", "codex"),
        ):
            with self.subTest(platform=platform), patch.object(sys, "platform", platform):
                for suffix in (".cmd", ".bat", ".ps1", ".js", ".mjs", ".cjs", ""):
                    self.executable(self.scope / "codex" / "bin" / ("codex" + suffix), b"#!/usr/bin/env node\n")
                self.assertIsNone(runtime.find_managed_codex_exe(self.home))
                native = self.scope / package / "vendor" / target / "codex" / name
                self.executable(native)
                self.assertEqual(runtime.find_managed_codex_exe(self.home), str(native))
                native.unlink()

    def test_requires_execute_permission_on_posix(self):
        self.executable(self.scope / "codex" / "bin" / "codex")
        with patch.object(sys, "platform", "linux"), patch.object(os, "access", return_value=False):
            self.assertIsNone(runtime.find_managed_codex_exe(self.home))

    def test_rejects_reparse_points_in_path_and_at_binary(self):
        self.executable(self.exe)
        lstat = os.lstat
        for link in (self.root.parent, self.root, self.scope, self.exe.parent, self.exe):
            def fake_lstat(path, **kwargs):
                if Path(path) == link:
                    return SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return lstat(path, **kwargs)

            with self.subTest(link=link), patch.object(os, "lstat", side_effect=fake_lstat):
                self.assertIsNone(runtime.find_managed_codex_exe(self.home))

    def test_metadata_is_local_only_and_distinguishes_active_install(self):
        with patch("subprocess.run", side_effect=AssertionError("unexpected subprocess")):
            self.npm.return_value = None
            self.assertEqual(runtime.get_codex_install_metadata(None, home_dir=self.home), {
                "source": "none", "can_setup": False, "can_remove_managed": False,
                "install_command": "npm install -g @openai/codex", "npm_available": False,
            })
            self.npm.return_value = "npm"
            self.executable(self.exe)
            other = runtime.get_codex_install_metadata("other", home_dir=self.home)
            self.assertEqual(other["source"], "existing")
            self.assertTrue(other["can_remove_managed"])
            self.assertTrue(other["can_setup"] and other["npm_available"])
            alias = self.exe.parent / ".." / "codex" / self.name
            self.assertEqual(runtime.get_codex_install_metadata(str(alias))["source"], "managed")
        self.run.assert_not_called()

    def test_force_install_uses_private_prefix_and_verifies_native_cli(self):
        self.run.side_effect = self.install
        self.detect.side_effect = None
        self.detect.return_value = "existing"
        res = runtime.setup_codex_runtime(home_dir=self.home, force_reinstall=True, timeout_sec=42)
        self.detect.assert_called_once_with(None)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["codex_exe"], str(self.exe))
        self.assertEqual(res["version"], "1.2.3")
        self.assertEqual(self.run.call_args_list, [
            call(["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund",
                  "--registry=https://registry.npmjs.org", "--prefix", str(self.stage), "@openai/codex"], timeout=42),
            call([self.staged_exe, "--version"], timeout=15),
        ])
        self.assertEqual(list(self.root.parent.iterdir()), [self.root])

    def test_missing_npm(self):
        self.npm.return_value = None
        result = runtime.setup_codex_runtime(home_dir=self.home)
        self.assertFalse(result["ok"])
        self.assertIn("npm install -g @openai/codex", result["error"])
        self.assertEqual(result["steps"], [{"id": "check_npm", "status": "failed", "detail": result["error"]}])
        self.run.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_npm_errors(self):
        for failure, detail in ((subprocess.CompletedProcess([], 2, "", "discard" + "x" * 400), "x" * 400),
                                (OSError("unavailable"), "unavailable"),
                                (subprocess.TimeoutExpired("npm", 1), "timed out")):
            with self.subTest(detail=detail):
                self.run.side_effect = [failure]
                res = runtime.setup_codex_runtime(home_dir=self.home)
                self.assertFalse(res["ok"])
                self.assertEqual(res["steps"][-1]["status"], "failed")
                self.assertIn(detail, res["error"])
                self.assertNotIn("discard", res["error"])
                self.assertEqual(list(self.root.parent.iterdir()), [])

    def test_missing_binary_and_failed_verification(self):
        success = subprocess.CompletedProcess([], 0, "", "")
        self.run.return_value = success
        res = runtime.setup_codex_runtime(home_dir=self.home)
        self.assertFalse(res["ok"])
        self.assertIn("native codex binary", res["error"].lower())
        self.assertEqual(list(self.root.parent.iterdir()), [])
        self.detect.side_effect = lambda _: runtime.find_managed_codex_exe(self.home)
        self.run.side_effect = self.install
        self.version.side_effect = [
            success,
            subprocess.CompletedProcess([], 0, "invalid command\n", ""),
            subprocess.CompletedProcess([], 0, "", "codex-cli 1.2.3\n"),
            subprocess.CompletedProcess([], 1, "", "bad cli"),
            OSError("bad file"),
        ]
        for attempt in range(5):
            with self.subTest(attempt=attempt):
                res = runtime.setup_codex_runtime(home_dir=self.home)
                self.assertFalse(res["ok"])
                self.assertIn("verification failed", res["error"])
                self.assertFalse(self.root.exists())
                self.assertIsNone(runtime.find_managed_codex_exe(self.home))
                self.assertEqual(list(self.root.parent.iterdir()), [])

    def test_failed_promotion_restores_previous_install(self):
        self.executable(self.exe, b"previous")
        self.run.side_effect = self.install
        replace = os.replace

        def fail_promotion(src, dst):
            if src == self.stage:
                raise OSError("promotion failed")
            return replace(src, dst)

        with patch.object(os, "replace", side_effect=fail_promotion):
            res = runtime.setup_codex_runtime(home_dir=self.home, force_reinstall=True)
        self.assertFalse(res["ok"])
        self.assertIn("promotion failed", res["error"])
        self.assertEqual(self.exe.read_bytes(), b"previous")
        self.assertEqual(list(self.root.parent.iterdir()), [self.root])

    def test_removal_is_scoped_and_idempotent(self):
        self.executable(self.exe)
        keep = self.root.parent / "auth.json"
        keep.write_text("untouched", encoding="utf-8")
        for expected in (True, False):
            result = runtime.remove_managed_codex_runtime(home_dir=self.home)
            self.assertTrue(result["ok"])
            self.assertIs(result["removed"], expected)
            self.assertFalse(self.root.exists())
            self.assertEqual(keep.read_text(encoding="utf-8"), "untouched")

    def test_refuses_linked_codex_root(self):
        outside = self.home / "outside"
        native = outside / self.exe.relative_to(self.root.parent)
        self.executable(native, b"untouched")
        if sys.platform == "win32":
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", self.root.parent, outside],
                           check=True, capture_output=True)
        else:
            self.root.parent.symlink_to(outside, target_is_directory=True)
        before = set(outside.rglob("*"))
        self.assertIsNone(runtime.find_managed_codex_exe(self.home))
        self.assertIsNone(runtime._find_native_codex_exe(self.root))
        self.assertFalse(runtime.setup_codex_runtime(home_dir=self.home)["ok"])
        self.detect.assert_not_called()
        self.npm.assert_not_called()
        self.run.assert_not_called()
        with self.assertRaises(OSError):
            runtime.remove_managed_codex_runtime(home_dir=self.home)
        self.assertEqual(set(outside.rglob("*")), before)
        self.assertEqual(native.read_bytes(), b"untouched")

    def test_refuses_linked_runtime(self):
        self.executable(self.exe)
        outside = self.home / "outside"
        self.root.rename(outside)
        try:
            self.root.symlink_to(outside, target_is_directory=True)
        except OSError:  # Windows without symlink privileges
            self.enterContext(patch("os.lstat", return_value=SimpleNamespace(st_mode=stat.S_IFLNK)))
        self.assertIsNone(runtime.find_managed_codex_exe(self.home))
        with self.assertRaises(OSError):
            runtime.remove_managed_codex_runtime(home_dir=self.home)
        self.assertFalse(runtime.setup_codex_runtime(home_dir=self.home)["ok"])
        self.run.assert_not_called()
        self.assertTrue((outside / self.exe.relative_to(self.root)).is_file())

    def test_client_actions_without_auth_refresh_status_and_keep_session_engine(self):
        client = CodexAppServerClient()
        self.addCleanup(client.shutdown)
        client.set_prefs({"execution_engine": "gemini-cli"}, session_key="chat")
        self.run.side_effect = self.install
        snap = {"engines": [{"id": "codex"}], "engines_revision": 7}
        with (patch("codex_mcp.client.find_codex_exe", side_effect=lambda _: runtime.find_managed_codex_exe()),
              patch("codex_mcp.client.get_pi_status", side_effect=lambda *a, **kw: {"ready": False}),
              patch.object(client.engine_registry, "snapshot", return_value=snap) as snapshot,
              patch.object(client, "set_prefs") as save):
            for action, source in (("setup_codex", "managed"), ("remove_managed_codex", "none")):
                client._resolved_exe = sys.executable
                client._user_agent = "codex_mcp/9.9.9"
                result = client.manage_pi_agent(action=action, session_key="chat", switch_to_pi=True, cwd=str(self.home))
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["action"], action)
                self.assertIsNone(client._resolved_exe)
                self.assertIsNone(client._user_agent)
                status = result["status"]
                self.assertEqual(status["execution_engine"], "gemini-cli")
                info = result["codex_runtime"]
                self.assertEqual(info, status["codex_runtime"])
                self.assertEqual(info["source"], source)
                self.assertEqual(info["version"], "1.2.3" if source == "managed" else None)
                self.assertFalse(info["auth_ready"])
                self.assertFalse(info["ready"])
                self.assertTrue(snapshot.call_args.kwargs["force_probe"])
                self.assertEqual(snapshot.call_args.kwargs["cwd"], str(self.home))
                for key, value in snap.items():
                    self.assertEqual(status[key], value)
                    self.assertEqual(result[key], value)
            save.assert_not_called()
        self.assertFalse((self.root.parent / "auth.json").exists())
        self.assertEqual(self.run.call_count, 2)

    def test_app_dispatch_and_formatting(self):
        client = Mock()
        for action in ("setup_codex", "remove_managed_codex"):
            client.manage_pi_agent.return_value = {"action": action, "ok": True, "codex_runtime": {"source": "existing"}}
            response = run_server.handle_message(client, {
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "codex-app-pi-agent", "arguments": {
                    "action": action, "session_key": "chat", "force_reinstall": True,
                }},
            })
            self.assertFalse(response.get("isError"), response)
            client.manage_pi_agent.assert_called_with(action=action, session_key="chat", force_reinstall=True,
                                                      switch_to_pi=False)
            text = response["content"][0]["text"]
            self.assertIn("Codex CLI", text)
            self.assertIn(action, text)
            self.assertNotIn("Pi Agent", text)
