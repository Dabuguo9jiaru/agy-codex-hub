import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from codex_mcp.engines.cli_runner import run_external_cli_turn
from codex_mcp.engines.processes import resolve_cli_command
from codex_mcp.engines.registry import EngineRegistry
from codex_mcp.engines.store import CustomEngineStore
from codex_mcp.engines.threads import ExternalThreadStore

PROMPT = '测试 & | % "double" \'single\'\n--flag'
MOCK = r"""
import sys, json, os
from pathlib import Path
mode = sys.argv[1]
args = sys.argv[2:]
prompt = sys.stdin.buffer.read().decode("utf8")
Path("received.json").write_text(json.dumps([args, prompt, os.getenv("VISIBLE"), os.getenv("PRIVATE")]))
def send(**kwargs):
    print(json.dumps(kwargs), flush=True)
if mode == "claude-code":
    send(type="system", subtype="init", session_id="sid", model="claude")
    send(type="assistant", message={"content":[{"type":"text","text":"partial"},{"type":"tool_use","name":"Read","id":"t"}]})
    send(type="user", message={"content":[{"type":"tool_result","tool_use_id":"t"}]})
    send(type="result", result="hello", usage={"input_tokens":3,"output_tokens":2}, is_error=False)
elif mode == "gemini-cli":
    send(type="init", session_id="sid", model="gemini")
    send(type="message", role="user", content="ignore")
    send(type="tool_use", tool_name="read", tool_id="t")
    send(type="tool_result", tool_id="t")
    for text in ["he","llo"]:
        send(type="message", role="assistant", content=text, delta=True)
    send(type="result", status="success", stats={"total_tokens":5})
elif mode == "opencode":
    send(sessionID="sid", part={"type":"tool","tool":"read","callID":"t","state":{"status":"completed"}})
    send(sessionID="sid", part={"type":"text","text":"hello"})
    send(sessionID="sid", part={"type":"step-finish","tokens":{"input":3,"output":2}})
elif mode == "json":
    print(json.dumps(dict(thread_id="sid", output="hello", model="local", usage=dict(total_tokens=5)),indent=2))
elif mode == "jsonl":
    send(type="init", session_id="sid")
    send(type="tool", name="read")
    send(type="delta", delta="he")
    send(type="text", text="llo")
    send(type="result", usage={"input":3,"output":2})
elif mode == "error":
    send(type="result", is_error=True, errors=["rejected"])
elif mode == "overflow":
    sys.stderr.buffer.write(b"x" * 1200000)
else:
    sys.stdout.buffer.write(prompt.encode("utf8") or b"arg")
"""


class TestExternalRunner(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = ExternalThreadStore(self.root / "threads.json")
        self.registry = EngineRegistry(CustomEngineStore(self.root / "engines.json"))
        self.script = self.root / "mock cli.py"
        self.script.write_text(MOCK, encoding="utf8")

    def custom(self, fmt="text", **options):
        cfg = dict(id="local", name="Local", executable=sys.executable, supports_readonly=True,
                   args=[str(self.script), fmt], output_format=fmt, resume_flag="--resume")
        self.registry.store.save({**cfg, **options})
        return self.registry.resolve("local")

    def turn(self, spec, **kwargs):
        options = dict(spec=spec, thread_store=self.store, prompt=PROMPT, cwd=str(self.root), sandbox="read-only")
        return run_external_cli_turn(**{**options, **kwargs})

    def received(self):
        return json.loads((self.root / "received.json").read_text())

    def test_native_cli_protocols(self):
        for eid, flags, resume in [
            ("claude-code", ["--permission-mode", "plan"], "--resume"),
            ("gemini-cli", ["--approval-mode", "plan"], "-r"),
            ("opencode", ["--agent", "plan"], "-s"),
        ]:
            spec = self.registry.get(eid)
            with self.subTest(engine=eid), patch("codex_mcp.engines.cli_runner.resolve_cli_command",
                                                  return_value=[sys.executable, str(self.script), eid]):
                snapshots, milestones = [], []
                result = self.turn(spec, reasoning_effort="ultra", progress_snapshot_cb=snapshots.append,
                                   milestone_cb=lambda *m: milestones.append(m))
                self.assertEqual(result["text"], "hello")
                self.assertEqual(result["provider_session_id"], "sid")
                self.assertEqual(result["token_usage"]["total_tokens"], 5)
                self.assertTrue(snapshots)
                self.assertEqual(snapshots[-1]["steps"][-1]["target"], "hello")
                self.assertEqual([m[0] for m in milestones], ["tool_start", "tool_end"])
                args, stdin, *_ = self.received()
                self.assertEqual(args[args.index(flags[0]):][:2], flags)
                self.assertNotIn("--model", args)
                self.assertNotIn("-m", args)
                self.assertEqual(stdin, PROMPT)
                self.assertNotIn(PROMPT, args)
                if eid == "claude-code":
                    self.assertIn("max", args)
                self.turn(spec, sandbox="workspace-write", thread_id=result["thread_id"], model="mine", prompt="x"*24001)
                args, stdin, *_ = self.received()
                self.assertEqual(args[args.index(resume)+1], "sid")
                self.assertIn("mine", args)
                self.assertEqual(len(stdin), 24001)
                self.assertNotIn("--yolo", args)
                self.assertNotIn("--dangerously-skip-permissions", args)

    def test_model_without_flag_requires_cli_confirmation(self):
        result = self.turn(self.custom(default_model="configured"), model="requested")
        self.assertIsNone(result["model"])
        self.assertEqual(self.received()[0], [])
        result = self.turn(self.custom("json", default_model="configured"), model="requested")
        self.assertEqual(result["model"], "local")

    def test_custom_formats_environment_and_resume(self):
        with patch.dict(os.environ, VISIBLE="allowed", PRIVATE="secret"):
            spec = self.custom(env_names=["VISIBLE"], model_flag="-m", default_model="own", readonly_args=["--plan"])
            result = self.turn(spec)
            self.assertEqual(result["text"], PROMPT)
            self.assertEqual(self.received(), [["--plan", "-m", "own"], PROMPT, "allowed", None])
            self.assertNotIn("allowed", self.registry.store.path.read_text())
        for fmt in ("json", "jsonl"):
            spec = self.custom(fmt)
            result = self.turn(spec, session_key="chat")
            tid = result["thread_id"]
            self.assertRegex(tid, "^ext_[0-9a-f]{16}$")
            self.assertEqual(result["text"], "hello")
            self.assertEqual(result["token_usage"]["total_tokens"], 5)
            with self.assertRaisesRegex(ValueError, "SCOPE"):
                self.turn(spec, session_key="wrong", thread_id=tid)
            self.turn(spec, session_key="chat", thread_id=tid)
            self.assertEqual(self.received()[0], ["--resume", "sid"])
            self.assertEqual(self.store.get(tid)["turn_count"], 2)
            with self.assertRaisesRegex(ValueError, "changed"):
                self.turn(self.custom(fmt), session_key="chat", thread_id=tid)

    def test_custom_arg_and_capabilities(self):
        self.turn(self.custom(prompt_transport="arg", prompt_arg_template="input={prompt}"))
        self.assertEqual(self.received()[:2], [["input="+PROMPT], ""])
        self.turn(self.custom(prompt_transport="arg", args=[str(self.script), "text", "{prompt}"]))
        self.assertEqual(self.received()[:2], [[PROMPT], ""])
        spec = self.custom(supports_readonly=False, supports_workspace_write=False, executable="does-not-exist")
        for sandbox in ("read-only", "workspace-write"):
            with self.assertRaisesRegex(ValueError, "refusing " + sandbox):
                self.turn(spec, sandbox=sandbox)

    def test_errors_timeout_and_limits(self):
        for mode, msg in [("error", "rejected"), ("overflow", "stderr limit")]:
            with self.assertRaisesRegex(RuntimeError, msg):
                self.turn(self.custom("jsonl", args=[str(self.script), mode]))
        with self.assertRaises(TimeoutError):
            self.turn(self.custom(args=["-c", "import time; time.sleep(8)"]), prompt="a"*1000000, idle_timeout_sec=0.3)
        self.assertFalse(self.store.list_all())

    @unittest.skipUnless(os.name == "nt", "Win32 process handles")
    def test_windows_cancel_kills_grandchild(self):
        script = (
            "import sys, subprocess, time; "
            "child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']); "
            "from pathlib import Path; Path('child.pid').write_text(str(child.pid)); print('ready',flush=True); time.sleep(30)"
        )
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        active = []
        handles = []

        def cancel(snap):
            if not handles:
                pid = int((self.root / "child.pid").read_text())
                handle = kernel.OpenProcess(0x100000, False, pid)
                self.assertTrue(handle)
                handles.append(ctypes.c_void_p(handle))
                active[0].request_abort()

        with self.assertRaisesRegex(RuntimeError, "CANCELLED"):
            self.turn(self.custom(args=["-c", script]), timeout_sec=5, progress_snapshot_cb=cancel,
                      on_register_active=lambda _, turn: active.append(turn))
        self.assertEqual(len(handles), 1)
        try:
            self.assertEqual(kernel.WaitForSingleObject(handles[0], 2000), 0)
        finally:
            kernel.CloseHandle(handles[0])

    def test_shim_resolution(self):
        js = self.root / "node_modules" / "@cli" / "agent" / "main.js"
        js.parent.mkdir(parents=True)
        js.touch()
        node = self.root / "node.exe"
        node.touch()
        for ext, prefix in [("cmd", "%dp0%"), ("ps1", "$basedir")]:
            shim = self.root / ("agent."+ext)
            shim.write_text(f'node "{prefix}\\node_modules\\@cli\\agent\\main.js" %*')
            self.assertEqual(resolve_cli_command(str(shim)), [str(node.resolve()), str(js.resolve())])
        native_exe = self.root / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        native_exe.parent.mkdir(parents=True)
        native_exe.touch()
        native_shim = self.root / "claude.cmd"
        native_shim.write_text('"%dp0%\\node_modules\\@anthropic-ai\\claude-code\\bin\\claude.exe" %*')
        self.assertEqual(resolve_cli_command(str(native_shim)), [str(native_exe.resolve())])
        batch = self.root / "unknown.bat"
        batch.write_text("@echo off")
        with self.assertRaisesRegex(ValueError, "batch"):
            resolve_cli_command(str(batch))
