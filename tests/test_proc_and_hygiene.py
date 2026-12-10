import ast
import os
from pathlib import Path
import re
import subprocess
import unittest
from unittest import mock

from codex_mcp import discovery, git_audit, updater
from codex_mcp.proc import run_noninteractive


REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = REPO_ROOT / "codex_mcp"
UI_SRC_DIR = REPO_ROOT / "ui" / "src"


class TestNonInteractiveSubprocess(unittest.TestCase):
    def test_windows_uses_isolated_stdio_and_hides_window(self) -> None:
        cmd = ["example"]
        cwd = Path("workspace")
        env = {"BASE": "value"}
        with (
            mock.patch("codex_mcp.proc.sys.platform", "win32"),
            mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True),
            mock.patch.object(subprocess, "run") as run,
        ):
            result = run_noninteractive(cmd, cwd=cwd, timeout=2, env=env)

        self.assertIs(result, run.return_value)
        run.assert_called_once_with(
            cmd, cwd=cwd, timeout=2, env=env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            check=False, creationflags=0x08000000,
        )

    def test_omits_creationflags_when_unavailable_or_not_on_windows(self) -> None:
        for platform, flag in [("linux", 0x08000000), ("win32", 0)]:
            with (
                self.subTest(platform=platform),
                mock.patch("codex_mcp.proc.sys.platform", platform),
                mock.patch.object(subprocess, "CREATE_NO_WINDOW", flag, create=True),
                mock.patch.object(subprocess, "run") as run,
            ):
                run_noninteractive(["example"])
                self.assertNotIn("creationflags", run.call_args.kwargs)

    def test_merges_extra_env_without_mutating_base_environment(self) -> None:
        inherited = {"INHERITED": "yes", "SETTING": "original"}
        explicit = {"EXPLICIT": "yes", "SETTING": "original"}
        extra = {"SETTING": "override", "ADDED": "yes"}
        with mock.patch.dict(os.environ, inherited, clear=True):
            for env, base in [(None, inherited), (explicit, explicit), ({}, {})]:
                with self.subTest(env=env), mock.patch.object(subprocess, "run") as run:
                    expected = {**base, **extra}
                    original_env = None if env is None else env.copy()
                    run_noninteractive(["example"], env=env, extra_env=extra)
                    self.assertEqual(run.call_args.kwargs["env"], expected)
                    self.assertEqual(dict(os.environ), inherited)
                    self.assertEqual(env, original_env)

    def test_git_callers_use_helper_and_disable_prompts(self) -> None:
        repo = Path("workspace")
        args = ["status"]
        git_env = {
            "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never",
            "GIT_ASKPASS": "", "SSH_ASKPASS": "", "SSH_ASKPASS_REQUIRE": "never",
        }
        completed = subprocess.CompletedProcess([], 2, " output\n", " error\n")
        with (
            mock.patch.dict(os.environ, {
                "GIT_TERMINAL_PROMPT": "1", "GCM_INTERACTIVE": "always",
                "GIT_ASKPASS": "configured-helper", "SSH_ASKPASS": "ssh-helper", "SSH_ASKPASS_REQUIRE": "force",
            }),
            mock.patch.object(subprocess, "run", return_value=completed) as run,
            mock.patch.object(git_audit, "run_noninteractive", wraps=run_noninteractive) as audit_run,
            mock.patch.object(updater, "run_noninteractive", wraps=run_noninteractive) as updater_run,
        ):
            self.assertIs(git_audit._run_git(str(repo), args), completed)
            self.assertEqual(updater._run_git(repo, args, timeout_sec=1), (2, "output", "error"))

        git = ["git", "-c", "core.askPass="]
        audit_run.assert_called_once_with([*git, "-C", str(repo), *args], timeout=10.0, extra_env=git_env)
        updater_run.assert_called_once_with([*git, *args], cwd=str(repo), timeout=3, extra_env=git_env)
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual({key: call.kwargs["env"][key] for key in git_env}, git_env)

    def test_appx_query_uses_helper_with_five_second_timeout(self) -> None:
        location = r"C:\程序文件\WindowsApps\OpenAI.Codex_example"
        completed = subprocess.CompletedProcess([], 0, f" {location}\n", "")
        with (
            mock.patch.object(subprocess, "run", return_value=completed) as run,
            mock.patch.object(discovery, "run_noninteractive", wraps=run_noninteractive) as appx_run,
        ):
            self.assertEqual(discovery._query_appx_install_location(), location)

        appx_run.assert_called_once_with(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
             "(Get-AppxPackage OpenAI.Codex).InstallLocation"],
            timeout=5,
        )
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")


class TestSubprocessHygiene(unittest.TestCase):
    def test_subprocess_run_is_confined_to_proc_module(self) -> None:
        violations = []
        for path in sorted(PACKAGE_DIR.glob("*.py")):
            if path.name == "proc.py":
                continue
            nodes = list(ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
            run_names = {"subprocess.run"}
            for node in nodes:
                if isinstance(node, ast.Import):
                    run_names.update(f"{item.asname}.run" for item in node.names if item.name == "subprocess" and item.asname)
                elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                    run_names.update(item.asname or item.name for item in node.names if item.name == "run")
            violations.extend(
                f"{path.name}:{node.lineno}"
                for node in nodes
                if isinstance(node, ast.Call) and ast.unparse(node.func) in run_names
            )
        self.assertEqual(violations, [], "Use run_noninteractive for one-shot subprocesses")

    def test_app_server_popen_keeps_stdin_pipe(self) -> None:
        tree = ast.parse((PACKAGE_DIR / "client.py").read_text(encoding="utf-8"))
        launches = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and ast.unparse(node.func) == "subprocess.Popen"
            and node.args
            and isinstance(node.args[0], (ast.List, ast.Tuple))
            and any(isinstance(arg, ast.Constant) and arg.value == "app-server" for arg in node.args[0].elts)
        ]
        self.assertTrue(launches, "Expected a codex app-server Popen call")
        for launch in launches:
            kwargs = {keyword.arg: ast.unparse(keyword.value) for keyword in launch.keywords}
            self.assertEqual(kwargs.get("stdin"), "subprocess.PIPE", "app-server requires stdin for JSON-RPC")


class TestUiSandboxHygiene(unittest.TestCase):
    _NATIVE_MODAL_RE = re.compile(r"\b(?:window|globalThis|self)\.(?:confirm|alert|prompt)\s*\(|(?<![.\w$])(?:confirm|alert|prompt)\s*\(")

    def test_ui_sources_ban_native_browser_modals(self) -> None:
        violations = []
        for path in sorted(UI_SRC_DIR.glob("*.ts")):
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                stripped = line.strip()
                if stripped.startswith("//") or stripped.startswith("*"):
                    continue
                if self._NATIVE_MODAL_RE.search(line):
                    violations.append(f"{path.name}:{lineno}: {stripped}")
        self.assertEqual(violations, [], "Use confirmDialog() instead of native browser modals blocked in sandboxed iframes")
