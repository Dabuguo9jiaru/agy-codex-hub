"""Unit tests for Pi Agent runtime discovery, one-click setup, and OAuth bridge."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from codex_mcp import pi_runtime


def _make_jwt(payload: dict) -> str:
    hdr = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').decode("ascii").rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"{hdr}.{body}.sig"


class TestPiRuntime(unittest.TestCase):
    def test_map_reasoning_to_pi_thinking(self) -> None:
        self.assertEqual(pi_runtime.map_reasoning_to_pi_thinking("low"), "low")
        self.assertEqual(pi_runtime.map_reasoning_to_pi_thinking("medium"), "medium")
        self.assertEqual(pi_runtime.map_reasoning_to_pi_thinking("high"), "high")
        self.assertEqual(pi_runtime.map_reasoning_to_pi_thinking("xhigh"), "xhigh")
        self.assertEqual(pi_runtime.map_reasoning_to_pi_thinking("max"), "max")
        self.assertEqual(pi_runtime.map_reasoning_to_pi_thinking("ultra"), "max")
        self.assertEqual(pi_runtime.map_reasoning_to_pi_thinking("persistent"), "max")
        self.assertEqual(pi_runtime.map_reasoning_to_pi_thinking(None), "medium")

    def test_wsl_bash_filter(self) -> None:
        self.assertTrue(pi_runtime._is_wsl_bash(r"C:\Windows\System32\bash.exe"))
        self.assertTrue(pi_runtime._is_wsl_bash(r"C:\WINDOWS\SysWOW64\bash.exe"))
        self.assertFalse(pi_runtime._is_wsl_bash(r"E:\Tools\Git\bin\bash.exe"))

    def test_sync_codex_oauth_to_isolated_pi_dir_preserves_other_providers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            codex_home.mkdir()
            access = _make_jwt({"exp": 1900000000, "https://api.openai.com/auth": {"chatgpt_account_id": "acc_jwt"}})
            id_tok = _make_jwt({"email": "dev@example.com"})
            (codex_home / "auth.json").write_text(
                json.dumps({
                    "auth_mode": "chatgpt",
                    "tokens": {
                        "access_token": access,
                        "refresh_token": "rt_secret",
                        "id_token": id_tok,
                        "account_id": "acc_explicit",
                    },
                }),
                encoding="utf-8",
            )
            agent_dir = pi_runtime.pi_agent_dir_for_account("work-1", home_dir=home)
            agent_dir.mkdir(parents=True)
            (agent_dir / "auth.json").write_text(
                json.dumps({"anthropic": {"type": "api_key", "key": "sk-ant-keep"}}),
                encoding="utf-8",
            )
            with mock.patch.object(pi_runtime, "_restrict_owner_only", return_value=None):
                res = pi_runtime.sync_codex_auth_to_pi(codex_home, "work-1", home_dir=home)
            self.assertTrue(res["ok"])
            self.assertEqual(res["provider"], "openai-codex")
            self.assertEqual(res["email"], "dev@example.com")

            written = json.loads((agent_dir / "auth.json").read_text(encoding="utf-8"))
            self.assertEqual(written["anthropic"]["key"], "sk-ant-keep")
            self.assertEqual(written["openai-codex"]["type"], "oauth")
            self.assertEqual(written["openai-codex"]["access"], access)
            self.assertEqual(written["openai-codex"]["refresh"], "rt_secret")
            self.assertEqual(written["openai-codex"]["expires"], 1900000000 * 1000)
            self.assertEqual(written["openai-codex"]["accountId"], "acc_explicit")

    def test_sync_codex_api_key_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            codex_home.mkdir()
            (codex_home / "auth.json").write_text(
                json.dumps({"auth_mode": "api_key", "OPENAI_API_KEY": "sk-test-123"}),
                encoding="utf-8",
            )
            with mock.patch.object(pi_runtime, "_restrict_owner_only", return_value=None):
                res = pi_runtime.sync_codex_auth_to_pi(codex_home, "default", home_dir=home)
            self.assertTrue(res["ok"])
            self.assertEqual(res["provider"], "openai")
            written = json.loads((Path(res["agent_dir"]) / "auth.json").read_text(encoding="utf-8"))
            self.assertEqual(written["openai"], {"type": "api_key", "key": "sk-test-123"})

    def test_setup_rejects_outdated_node(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            codex_home.mkdir()
            fake_runtime = {
                "installed": False, "source": "none", "version": None, "cli_js": None, "exe_path": None,
                "runtime_dir": str(pi_runtime.default_pi_runtime_root(home)),
                "node_exe": "node", "node_version": "v20.11.0", "node_ok": False,
                "npm_exe": "npm", "git_bash": None,
            }
            with mock.patch.object(pi_runtime, "find_pi_runtime", return_value=fake_runtime):
                res = pi_runtime.setup_pi_runtime(codex_home, "default", home_dir=home)
            self.assertFalse(res["ok"])
            self.assertIn("22.19.0", res["error"])

    def test_remove_managed_only_deletes_managed_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            codex_home.mkdir()
            managed = pi_runtime.default_pi_runtime_root(home)
            pkg = managed / "node_modules" / "@earendil-works" / "pi-coding-agent" / "dist" / "bundle"
            pkg.mkdir(parents=True)
            (pkg / "cli.js").write_text("// stub", encoding="utf-8")
            (managed / "node_modules" / "@earendil-works" / "pi-coding-agent" / "package.json").write_text(
                json.dumps({"version": pi_runtime.PI_PACKAGE_VERSION}), encoding="utf-8",
            )
            with mock.patch.object(pi_runtime, "_resolve_global_pi_cli_js", return_value=(None, None, None)):
                before = pi_runtime.find_pi_runtime(home_dir=home)
                self.assertTrue(before["installed"])
                self.assertEqual(before["source"], "managed")
                res = pi_runtime.remove_managed_pi_runtime(codex_home, "default", home_dir=home)
                self.assertTrue(res["ok"])
                self.assertTrue(res["removed"])
                self.assertFalse(managed.exists())

    def test_account_slugs_do_not_collide_and_acl_fails_closed(self) -> None:
        self.assertNotEqual(
            pi_runtime.pi_agent_dir_for_account("dev.one"),
            pi_runtime.pi_agent_dir_for_account("dev_one"),
        )
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            codex_home.mkdir()
            (codex_home / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": "sk-secret"}), encoding="utf-8")
            with mock.patch.object(pi_runtime, "_restrict_owner_only", return_value="icacls failed"):
                with self.assertRaises(OSError):
                    pi_runtime.sync_codex_auth_to_pi(codex_home, "default", home_dir=home)
            auth_file = pi_runtime.pi_agent_dir_for_account("default", home_dir=home) / "auth.json"
            self.assertFalse(auth_file.exists())

    def test_auth_readiness_requires_codex_auth_and_strict_managed_version(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            codex_home.mkdir()
            agent_dir = pi_runtime.pi_agent_dir_for_account("default", home_dir=home)
            agent_dir.mkdir(parents=True)
            (agent_dir / "auth.json").write_text(
                json.dumps({"openai-codex": {"type": "oauth", "access": "stale"}}),
                encoding="utf-8",
            )
            st = pi_runtime.inspect_pi_auth_state(codex_home, "default", home_dir=home)
            self.assertFalse(st["auth_ready"])

            (codex_home / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": "sk-ok"}), encoding="utf-8")
            bad_rt = {
                "installed": True, "source": "managed", "version": "1.9.0",
                "cli_js": "/x/cli.js", "exe_path": None, "runtime_dir": str(home),
                "node_exe": "node", "node_version": "v24.0.0", "node_ok": True,
                "npm_exe": "npm", "git_bash": "/bin/bash",
            }
            with mock.patch.object(pi_runtime, "find_pi_runtime", return_value=bad_rt):
                status = pi_runtime.get_pi_status(codex_home, "default", home_dir=home)
            self.assertFalse(status["ready"])


if __name__ == "__main__":
    unittest.main()
