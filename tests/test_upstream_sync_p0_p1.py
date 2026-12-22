"""Regression tests for upstream sync items P0-1, P1-1, P1-2, and P1-3."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import run_server
from codex_mcp.client import CodexAppServerClient
from codex_mcp.discovery import _default_codex_home, read_codex_defaults
from codex_mcp.prefs import ACCOUNT_PREF_FIELDS, DEFAULT_PREFS, read_prefs, write_prefs
from codex_mcp.telemetry import TelemetryStore


REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"


_MARKDOWN_AND_CHIPS_NODE_DRIVER = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

globalThis.window = { localStorage: { getItem: () => null, setItem: () => {} } };
globalThis.document = { documentElement: { lang: "zh-CN" } };

const uiDir = process.env.UI_DIR;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

const entryCode = `
export { renderLightMarkdown } from ${JSON.stringify(process.env.MARKDOWN_SRC)};
export { renderFileChips } from ${JSON.stringify(process.env.SHARED_SRC)};
`;
const built = await esbuild.build({
  stdin: { contents: entryCode, resolveDir: uiDir, loader: "ts" },
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const mod = await import(`data:text/javascript;base64,${Buffer.from(built.outputFiles[0].text, "utf8").toString("base64")}`);
const { renderLightMarkdown, renderFileChips } = mod;

// 1. Local file links -> clickable .md-file-pill with stripped line anchors
const fileMd = renderLightMarkdown(
  "Edited [telemetry.py](file:///e:/repo/codex_mcp/telemetry.py#L10-L25) and [client.py](codex_mcp/client.py:42)",
);
assert.ok(fileMd.includes('class="md-file-pill"'));
assert.ok(fileMd.includes('data-file="e:/repo/codex_mcp/telemetry.py"'));
assert.ok(fileMd.includes('data-file="codex_mcp/client.py"'));
assert.ok(fileMd.includes(">telemetry.py</button>"));

// 2. Safe http(s) link vs blocked javascript:/data: links
const linkMd = renderLightMarkdown(
  "Docs [OpenAI](https://example.com/docs) and bad [xss](javascript:alert(1)) and [data](data:text/html,hi)",
);
assert.ok(linkMd.includes('href="https://example.com/docs"'));
assert.ok(linkMd.includes('rel="noopener noreferrer"'));
assert.ok(!linkMd.includes("javascript:"));
assert.ok(!linkMd.includes("data:text/html"));

// 3. Inline code protects markdown syntax inside backticks
const codeMd = renderLightMarkdown("Use `[not-a-link](foo.py)` and **bold**");
assert.ok(codeMd.includes('<code class="md-code">[not-a-link](foo.py)</code>'));
assert.ok(!codeMd.includes("md-file-pill"));
assert.ok(codeMd.includes("<strong>bold</strong>"));

// 4. GFM table rendering + escaped pipe + nested backtick inside link label
const tableMd = renderLightMarkdown(
  "| Item | Status |\n| --- | --- |\n| P0-1 | **Done** \\| OK |\n| P1-3 | [`markdown.ts`](ui/src/markdown.ts) |",
);
assert.ok(tableMd.includes('<table class="md-table">'));
assert.ok(tableMd.includes("<th>Item</th>"));
assert.ok(tableMd.includes("<td><strong>Done</strong> | OK</td>"));
assert.ok(tableMd.includes('data-file="ui/src/markdown.ts"'));
assert.ok(tableMd.includes(">markdown.ts</button>"));
assert.ok(!tableMd.includes("MDTOK"));

// 4b. Protocol-relative (//host/...), UNC (\\host\...), mixed slashes (/\host/...), and encoded file:///%5C... MUST be rejected
const remoteMd = renderLightMarkdown(
  "Bad [unc1](//remote-host/share/report.md) [unc2](\\\\remote-host\\share\\report.md) [mixed](/\\remote-host/share/report.md) [enc](file:///%5Cremote-host/share/report.md) [remote](file://remote-host/share/report.md)",
);
assert.ok(!remoteMd.includes("md-file-pill"));
assert.ok(!remoteMd.includes("data-file="));
assert.ok(!remoteMd.includes("href="));

// 5. renderFileChips shows +N overflow pill when totalCount > files.length
const chips = renderFileChips([{ path: "a.py", status: "M" }, { path: "b.py", status: "A" }], 12);
assert.ok(chips.includes("file-chip-more"));
assert.ok(chips.includes("+10"));
const noOverflow = renderFileChips([{ path: "a.py", status: "M" }], 1);
assert.ok(!noOverflow.includes("file-chip-more"));

console.log("UPSTREAM_UI_TESTS_OK");
"""


class TestUpstreamSyncP0P1(unittest.TestCase):
    def test_p0_telemetry_compaction_and_legacy_rewrite_preserves_fork_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "telemetry.jsonl"
            store = TelemetryStore(path)
            big_files = [{"path": f"src/file_{i}.py", "status": "M"} for i in range(120)]
            cid = store.start_call(
                tool="codex_run_task",
                model="gpt-6.3-astra",
                reasoning_effort="high",
                sandbox="workspace-write",
                cwd=tmp,
                prompt="refactor",
                session_key="chat:p0",
                engine="pi",
                profile_id="software_engineering",
            )
            store.finish_call(
                cid,
                status="completed",
                changed_files=big_files,
                wrapup_summary="preserved wrapup",
            )
            disk_rec = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(len(disk_rec["changed_files"]), TelemetryStore.MAX_RECORD_CHANGED_FILES)
            self.assertEqual(disk_rec["changed_files_total"], 120)
            self.assertEqual(disk_rec["engine"], "pi")
            self.assertEqual(disk_rec["profile_id"], "software_engineering")
            self.assertEqual(disk_rec["wrapup_summary"], "preserved wrapup")

            snap = store.get_snapshot(limit=10)
            self.assertEqual(len(snap["history"][0]["changed_files"]), TelemetryStore.MAX_SNAPSHOT_CHANGED_FILES)
            self.assertEqual(snap["history"][0]["changed_files_total"], 120)
            self.assertTrue(snap.get("revision"))

            # Unchanged revision skips full aggregation when idle
            unchanged = store.get_snapshot(limit=10, revision=snap["revision"])
            self.assertEqual(unchanged, {"unchanged": True, "revision": snap["revision"]})

            # Legacy bloated JSONL gets atomically compacted on read
            bloat_line = json.dumps({
                "call_id": "legacy-1",
                "timestamp": "2026-12-20T00:00:00+00:00",
                "date": "2026-12-20",
                "tool": "codex_run_task",
                "engine": "pi",
                "profile_id": "deep_debugging",
                "status": "completed",
                "changed_files": [{"path": f"legacy/f_{i}.ts", "status": "M"} for i in range(300)],
                "summary_preview": "x" * 2000,
            })
            path.write_text(bloat_line + "\n", encoding="utf-8")
            store2 = TelemetryStore(path)
            recs = store2.read_recent_records(limit=10)
            self.assertEqual(len(recs), 1)
            self.assertEqual(len(recs[0]["changed_files"]), TelemetryStore.MAX_RECORD_CHANGED_FILES)
            self.assertEqual(recs[0]["changed_files_total"], 300)
            self.assertEqual(recs[0]["engine"], "pi")
            self.assertEqual(recs[0]["profile_id"], "deep_debugging")
            rewritten = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(len(rewritten["changed_files"]), TelemetryStore.MAX_RECORD_CHANGED_FILES)

    def test_p0_concurrent_compaction_preserves_concurrent_append(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared-telemetry.jsonl"
            bloat_line = json.dumps({
                "call_id": "legacy-bloat",
                "timestamp": "2026-12-20T00:00:00+00:00",
                "date": "2026-12-20",
                "tool": "codex_run_task",
                "status": "completed",
                "changed_files": [{"path": f"legacy/f_{i}.ts", "status": "M"} for i in range(150)],
            })
            path.write_text(bloat_line + "\n", encoding="utf-8")

            store_a = TelemetryStore(path)
            store_b = TelemetryStore(path)
            orig_parse = store_a._parse_lines_from_disk_locked
            injected = {"done": False}

            def parse_with_concurrent_append():
                res = orig_parse()
                # Simulate store_b appending a new record right after store_a's unlocked initial read
                # and before store_a acquires _locked_telemetry to compact & rewrite.
                if not injected["done"]:
                    injected["done"] = True
                    cid_b = store_b.start_call(
                        tool="codex_ask", model="gpt-6.3-astra", reasoning_effort="low",
                        sandbox="read-only", cwd=tmp, prompt="concurrent",
                    )
                    store_b.finish_call(cid_b, status="completed", summary_preview="from store B")
                return res

            with patch.object(store_a, "_parse_lines_from_disk_locked", side_effect=parse_with_concurrent_append):
                recs = store_a.read_recent_records(limit=10)
            ids = [r["call_id"] for r in recs]
            self.assertIn("legacy-bloat", ids)
            self.assertEqual(len(ids), 2)
            # Verify on-disk file contains BOTH compacted legacy record AND store_b's new record
            disk_lines = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(disk_lines), 2)
            self.assertEqual(len(disk_lines[0]["changed_files"]), TelemetryStore.MAX_RECORD_CHANGED_FILES)
            self.assertEqual(disk_lines[1]["summary_preview"], "from store B")

    def test_p0_transition_preserves_thread_filter_and_trim_read_error_keeps_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tel-transition.jsonl"
            store = TelemetryStore(path)
            c1 = store.start_call(
                tool="codex_run_task", model="gpt-6.3-astra", reasoning_effort="high",
                sandbox="workspace-write", cwd=tmp, prompt="tA", session_key="chat:multi", thread_id="th-A",
            )
            store.finish_call(c1, status="failed", thread_id="th-A", error="CODEX_QUOTA_PAUSED: low")
            c2 = store.start_call(
                tool="codex_run_task", model="gpt-6.3-astra", reasoning_effort="high",
                sandbox="workspace-write", cwd=tmp, prompt="tB", session_key="chat:multi", thread_id="th-B",
            )
            store.finish_call(c2, status="failed", thread_id="th-B", error="CODEX_QUOTA_PAUSED: low")

            # Transition ONLY thread A -> must NOT touch or overwrite thread B
            res = store.transition_call_status(
                status="waiting_reset", session_key="chat:multi", thread_id="th-A", wrapup_owner="antigravity",
            )
            self.assertIsNotNone(res)
            self.assertEqual(res["call_id"], c1)
            recs = store.read_recent_records(limit=10)
            by_id = {r["call_id"]: r for r in recs}
            self.assertEqual(by_id[c1]["status"], "waiting_reset")
            self.assertEqual(by_id[c2]["status"], "failed")

            # Trim read error must NOT wipe existing history on disk
            store._line_count = TelemetryStore.TRIM_THRESHOLD + 5
            with patch.object(store, "_parse_lines_from_disk_locked", return_value=([], False, False)):
                c3 = store.start_call(
                    tool="codex_ask", model="gpt-6.3-astra", reasoning_effort="low",
                    sandbox="read-only", cwd=tmp, prompt="tC",
                )
                store.finish_call(c3, status="completed")
            remaining = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(remaining), 3)

    def test_p0_unchanged_fast_path_skips_list_recent_sidebar_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": str(Path(tmp) / "tel.jsonl")}):
                client = CodexAppServerClient()
                try:
                    first = run_server._call_tool(client, "agy-codex-app-get-telemetry", {"limit": 10})
                    rev1 = first["revision"]
                    with patch.object(
                        client, "list_recent_sidebar_sessions",
                        side_effect=AssertionError("must not aggregate recent sessions on unchanged poll"),
                    ):
                        same = run_server._call_tool(
                            client, "agy-codex-app-get-telemetry", {"limit": 10, "revision": rev1},
                        )
                    self.assertEqual(same, {"unchanged": True, "revision": rev1})
                finally:
                    client.shutdown()

    def test_p1_slim_fallback_preserves_admitted_job_generation_and_drains_busy_toggle(self) -> None:
        import sys
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_exe = root / "codex.exe"
            fake_exe.write_bytes(b"")
            with patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": str(root / "tel.jsonl")}):
                client = CodexAppServerClient(codex_exe=str(fake_exe))
                try:
                    spawned_cmds: list[list[str]] = []
                    real_popen = subprocess.Popen
                    fake_server_script = (
                        "import json, sys\n"
                        "if '--disable' in sys.argv:\n"
                        "    print('unsupported flag --disable', file=sys.stderr, flush=True)\n"
                        "    sys.exit(2)\n"
                        "for line in sys.stdin:\n"
                        "    msg = json.loads(line)\n"
                        "    method = msg.get('method')\n"
                        "    req_id = msg.get('id')\n"
                        "    if method == 'initialize':\n"
                        "        print(json.dumps({'id': req_id, 'result': {'userAgent': 'codex_mcp/1.0'}}), flush=True)\n"
                        "    elif method == 'account/read':\n"
                        "        print(json.dumps({'id': req_id, 'result': {'account': {'type': 'chatgpt', 'planType': 'plus'}}}), flush=True)\n"
                    )

                    def fake_popen(cmd, **kwargs):
                        spawned_cmds.append(list(cmd))
                        return real_popen([sys.executable, "-c", fake_server_script, *cmd[1:]], **kwargs)

                    # 1. Admitted job triggers cold start -> slim attempt disconnects/fails -> standard succeeds
                    #    WITHOUT bumping _job_connection_generation, so _check_job_connection() passes!
                    client._resolved_exe = str(fake_exe)
                    with client._state_lock:
                        admitted_gen = client._job_connection_generation
                    client._job_context.generation = admitted_gen
                    with patch("codex_mcp.client.subprocess.Popen", side_effect=fake_popen):
                        client.ensure_started()
                    self.assertEqual(len(spawned_cmds), 2)
                    self.assertIn("--disable", spawned_cmds[0])
                    self.assertNotIn("--disable", spawned_cmds[1])
                    # Must NOT raise "Codex connection changed during thread setup"!
                    client._check_job_connection()

                    # 2. Toggling slim_codex_runtime while a turn is in-flight defers restart until turn drains
                    live_proc = client._proc
                    self.assertIsNotNone(live_proc)
                    with client._state_lock:
                        client._in_flight_turns = 1
                    client.set_prefs({"slim_codex_runtime": False})
                    # Still alive while busy, marked pending restart
                    self.assertIs(client._proc, live_proc)
                    self.assertTrue(client._pending_slim_restart)
                    # Once turn finishes and drains to 0, pending restart terminates old process
                    client._release_turn()
                    client._apply_pending_slim_restart()
                    self.assertIsNone(client._proc)
                    self.assertFalse(client._pending_slim_restart)
                finally:
                    client._job_context.__dict__.clear()
                    client.shutdown()

    def test_p0_server_revision_invalidates_on_sidebar_sync_and_active_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("CODEX_TELEMETRY_FILE")
            os.environ["CODEX_TELEMETRY_FILE"] = str(Path(tmp) / "tel.jsonl")
            client = CodexAppServerClient()
            try:
                first = run_server._call_tool(client, "agy-codex-app-get-telemetry", {"limit": 10})
                rev1 = first["revision"]
                same = run_server._call_tool(client, "agy-codex-app-get-telemetry", {"limit": 10, "revision": rev1})
                self.assertEqual(same, {"unchanged": True, "revision": rev1})
                self.assertIn("Unchanged", run_server._format_tool_output("codex_get_telemetry", same))

                # Recording a sidebar sync invalidates the revision immediately
                client.record_sidebar_sync("chat:new-sync")
                after_sync = run_server._call_tool(
                    client, "agy-codex-app-get-telemetry", {"limit": 10, "revision": rev1},
                )
                self.assertFalse(after_sync.get("unchanged"))
                self.assertNotEqual(after_sync["revision"], rev1)
            finally:
                client.shutdown()
                if old_env is None:
                    os.environ.pop("CODEX_TELEMETRY_FILE", None)
                else:
                    os.environ["CODEX_TELEMETRY_FILE"] = old_env

    def test_p1_slim_runtime_discovery_prefs_and_fallback(self) -> None:
        self.assertTrue(DEFAULT_PREFS["slim_codex_runtime"])
        self.assertIn("slim_codex_runtime", ACCOUNT_PREF_FIELDS)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefs_path = root / "prefs.json"
            self.assertTrue(read_prefs(prefs_path)["slim_codex_runtime"])
            updated = write_prefs(prefs_path, {"slim_codex_runtime": False})
            self.assertFalse(updated["slim_codex_runtime"])

            # Discovery reads mcp_server_names from config.toml
            codex_home = root / ".codex"
            codex_home.mkdir()
            (codex_home / "config.toml").write_text(
                'model = "gpt-6.3-astra"\n[mcp_servers.alpha]\ncommand = "a"\n[mcp_servers."weird.srv"]\ncommand = "b"\n',
                encoding="utf-8",
            )
            defaults = read_codex_defaults(codex_home)
            self.assertEqual(defaults["mcp_server_names"], ["alpha", "weird.srv"])

            # Windows HOMEDRIVE/HOMEPATH fallback
            fake_home = root / "empty_home"
            fake_home.mkdir()
            with (
                patch("codex_mcp.discovery.sys.platform", "win32"),
                patch("codex_mcp.discovery.Path.home", return_value=fake_home),
                patch.dict(os.environ, {"CODEX_HOME": "", "HOMEDRIVE": str(root.drive), "HOMEPATH": str(root)[len(root.drive):]}, clear=False),
            ):
                if root.drive:
                    self.assertEqual(_default_codex_home(), codex_home)

            # Client builds slim args and falls back to standard launch if slim fails
            with patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": str(root / "tel.jsonl")}):
                client = CodexAppServerClient()
                try:
                    with patch.object(client, "_active_codex_home_path", return_value=codex_home):
                        extra = client._build_app_server_extra_args(slim=True)
                    self.assertIn("model_verbosity=low", extra)
                    self.assertIn("--disable", extra)
                    self.assertIn("memories", extra)
                    self.assertIn("plugins", extra)
                    self.assertIn("mcp_servers.alpha.enabled=false", extra)
                    self.assertIn('mcp_servers."weird.srv".enabled=false', extra)
                    self.assertEqual(client._build_app_server_extra_args(slim=False), [])

                    calls: list[bool] = []

                    def fake_start_once(*, use_slim: bool, **_kwargs: object) -> None:
                        calls.append(use_slim)
                        if use_slim:
                            raise RuntimeError("unsupported flag")

                    with (
                        patch.object(client, "_slim_runtime_enabled", return_value=True),
                        patch.object(client, "_start_once_locked", side_effect=fake_start_once),
                    ):
                        client._start_locked()
                    self.assertEqual(calls, [True, False])
                finally:
                    client.shutdown()

    def test_p1_build_dist_uses_lf_only(self) -> None:
        for name in ("sidebar.html", "dashboard.html", "card.html"):
            raw = (UI_DIR / "dist" / name).read_bytes()
            self.assertNotIn(b"\r\n", raw, f"{name} should use LF-only line endings")

    def test_p1_2_dynamic_quota_window_header(self) -> None:
        weekly_only = {
            "primary": {"remaining_percent": 73, "window_minutes": 10080},
            "secondary": None,
        }
        hdr = run_server._format_tool_output("codex_app_quota", weekly_only)
        self.assertEqual(hdr.splitlines()[0], "[Codex Quota | Weekly Remaining: 73%]")
        self.assertNotIn("None%", hdr.splitlines()[0])

        both = {
            "primary": {"remaining_percent": 82, "window_minutes": 300},
            "secondary": {"remaining_percent": 73, "window_minutes": 10080},
        }
        self.assertEqual(
            run_server._format_tool_output("codex_app_quota", both).splitlines()[0],
            "[Codex Quota | 5h Remaining: 82% | Weekly Remaining: 73%]",
        )
        self.assertEqual(
            run_server._format_tool_output("codex_app_quota", {"primary": None, "secondary": None}).splitlines()[0],
            "[Codex Quota | Unavailable]",
        )

    def test_p1_3_markdown_pills_tables_and_file_chips(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not available")
        env = dict(os.environ)
        env["UI_DIR"] = str(UI_DIR)
        env["MARKDOWN_SRC"] = str(UI_DIR / "src" / "markdown.ts")
        env["SHARED_SRC"] = str(UI_DIR / "src" / "shared.ts")
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", _MARKDOWN_AND_CHIPS_NODE_DRIVER],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("UPSTREAM_UI_TESTS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
