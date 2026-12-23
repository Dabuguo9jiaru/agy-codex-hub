import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from codex_mcp.client import CodexAppServerClient
from codex_mcp.progress import TurnProgressTracker
from codex_mcp.telemetry import TelemetryStore
import run_server


_COMMAND_CLASSIFICATION_CASES = [
    (r'''"C:\Program Files\PowerShell\7\pwsh.exe" -NoProfile -NonInteractive -Command "python -m pytest -q"''', "run_tests"),
    ("powershell.EXE -c 'Get-Content -Path foo.py'", "read_file"),
    ("cmd.exe /d /C \"npm test\"", "run_tests"),
    ("bash -lc 'cargo test'", "run_tests"), ("sh -c 'go test ./...'", "run_tests"),
    ("python -m unittest", "run_tests"), ("npx vitest", "run_tests"), ("jest", "run_tests"),
    ("npm run build", "run_build"), ("cargo build", "run_build"), ("tsc --noEmit", "run_build"),
    ("vite", "run_build"), ("eslint .", "run_build"), ("python -m ruff check", "run_build"),
    ("mypy .", "run_build"), ("flake8", "run_build"), ("git rev-parse HEAD", "git_op"),
    ("git status", "git_op"), ("git diff", "git_op"), ("git push", "run_command"),
    ("echo pytest", "run_command"), ("python script.py test", "run_command"),
    ("Select-String -Pattern foo", "search_code"), ("grep foo", "search_code"),
    ("Get-ChildItem .", "list_files"), ("dir", "list_files"), ("ls", "list_files"),
    ("find .", "list_files"), ("cat a", "read_file"), ("sed -n 1p a", "read_file"),
    ("head a", "read_file"), ("tail a", "read_file"),
]


def _check_command_classification(command, action):
    tracker = TurnProgressTracker()
    tracker.on_item_completed({"type": "commandExecution", "command": command,
                               "commandActions": [{"type": "unknown", "command": command}]})
    assert tracker.snapshot()["steps"][0]["action"] == action


def test_windows_paths_actions_and_status():
    tracker = TurnProgressTracker(cwd=r"C:\work")
    item = {"type": "commandExecution", "id": "read", "command": "git status", "commandActions": [
        {"type": "unknown"}, {"type": "read", "path": r"C:\work\src\a.py"}, {"type": "search", "query": "b"},
    ]}
    tracker.on_item_started(item)
    tracker.on_item_completed({**item, "exitCode": 0, "durationMs": 0})
    row, = tracker.snapshot()["steps"]
    assert (row["action"], row["target"], row["exit_code"], row["duration_ms"]) == ("read_file", "src/a.py", 0, 0)
    tracker.on_item_completed({"type": "commandExecution", "commandActions": [{"type": "search", "query": "needle"}]})
    tracker.on_item_completed({"type": "commandExecution", "commandActions": [{"type": "listFiles", "path": "src"}]})
    tracker.on_item_completed({"type": "commandExecution", "command": r'pwsh -c Get-Content "C:\work\src\my file.py"'})
    assert [s["target"] for s in tracker.snapshot()["steps"][1:]] == ["needle", "src", "src/my file.py"]
    tracker.on_item_completed({"type": "commandExecution", "command": "rg x", "exitCode": 1, "status": "failed"})
    assert tracker.snapshot()["steps"][-1]["status"] == "completed"
    for command, code, status in (("rg x", 1, "completed"), ("grep x", 1, "completed"),
                                  ("Select-String x", 1, "completed"), ("rg x", 2, "failed"),
                                  ("pytest", 1, "failed"), ("git diff", 1, "failed")):
        tracker.on_item_completed({"type": "commandExecution", "command": command, "exitCode": code})
        row = tracker.snapshot()["steps"][-1]
        assert (row["status"], row["exit_code"]) == (status, code)
    tracker.on_item_completed({"type": "commandExecution", "status": "declined", "exitCode": 0})
    assert tracker.snapshot()["steps"][-1]["status"] == "declined"
    assert tracker.snapshot()["steps"][0]["detail"] == "git status"
    assert tracker.snapshot()["activity_stats"]["failed_actions"] == 4


def test_file_changes_and_stage_order():
    t = TurnProgressTracker(cwd="/repo")
    t.on_item_completed({"type": "commandExecution", "command": "cat README"})
    add = {"path": "/repo/src/a", "kind": {"type": "add"}, "diff": "--- /dev/null\n+++ b/a\n+new\n+line"}
    move = {"path": "/repo/b", "kind": {"type": "update", "move_path": "/repo/c"}, "diff": "-old\n+new"}
    delete = {"path": "/repo/d", "kind": {"type": "delete"}, "diff": "-old"}
    t.on_item_completed({"type": "fileChange", "changes": [add]})
    t.on_item_started({"type": "fileChange", "id": "f", "changes": [move]})
    t.on_item_completed({"type": "fileChange", "id": "f", "changes": [add, move, delete]})
    t.on_item_completed({"type": "fileChange", "changes": [delete], "status": "declined"})
    t.on_item_completed({"type": "commandExecution", "command": "pytest"})
    t.on_item_completed({"type": "agentMessage", "phase": "final_answer", "text": "done"})
    snap = t.snapshot()
    assert [s["action"] for s in snap["steps"][1:4]] == ["create_file", "edit_file", "delete_file"]
    row = snap["steps"][2]
    assert (row["target"], row["detail"], row["files_count"]) == ("src/a", "src/a, b, d", 3)
    assert (row["lines_added"], row["lines_removed"]) == (3, 2)
    assert snap["steps"][3]["status"] == "declined"
    assert snap["activity_stats"]["files_touched"] == 3
    assert snap["activity_stats"]["edits"] == 2
    assert snap["stages_seen"] == ["preparing", "exploring", "editing", "verifying", "responding"]


def test_tools_and_other_items():
    t = TurnProgressTracker(cwd=r"\\server\share\project")
    tool = {"type": "mcpToolCall", "id": "a", "tool": "fetch", "server": "docs", "arguments": {"x": "RAW"}}
    t.on_item_started(tool)
    t.on_mcp_progress("wrong", "wrong")
    t.on_mcp_progress("a", "loading TOKEN=RAW")
    step, = t.snapshot()["steps"]
    assert step["detail"] == "loading TOKEN=[REDACTED]"
    t.on_item_completed({**tool, "durationMs": 32, "status": "failed", "error": {"message": "error --token RAW"}})
    t.on_item_completed({"type": "dynamicToolCall", "namespace": "ns", "tool": "look", "success": False})
    t.on_item_completed({"type": "collabAgentToolCall", "tool": "spawnAgent"})
    t.on_item_completed({"type": "subAgentActivity", "kind": "wait"})
    t.on_item_completed({"type": "webSearch", "query": "weather"})
    t.on_item_completed({"type": "imageView", "path": r"\\server\share\project\a.png"})
    for kind in ("enteredReviewMode", "exitedReviewMode"):
        t.on_item_completed({"type": kind, "review": "check"})
    t.on_item_started({"type": "contextCompaction", "id": "cc"})
    t.on_thread_compacted()
    t.on_item_completed({"type": "contextCompaction", "id": "cc"})
    t.on_thread_compacted()
    rows = t.snapshot()["steps"]
    assert [s["action"] for s in rows] == [
        "mcp_tool", "dynamic_tool", "subagent", "subagent", "web_search", "view_image",
        "review_mode", "review_mode", "compact",
    ]
    assert (rows[0]["tool_name"], rows[0]["target"], rows[0]["duration_ms"]) == ("docs/fetch", "docs · fetch", 32)
    assert rows[0]["detail"].startswith("error")
    assert rows[0]["status"] == rows[1]["status"] == "failed"
    assert rows[1]["tool_name"] == "ns/look"
    assert [s["target"] for s in rows[2:8]] == ["spawnAgent", "wait", "weather", "a.png", "check", "check"]
    assert "RAW" not in json.dumps(t.snapshot())


def test_reasoning_and_message_streams_do_not_displace_tools():
    t = TurnProgressTracker()
    for i in range(20):
        t.on_item_completed({"type": "commandExecution", "command": f"echo {i}"})
    before = t.snapshot()["steps"]
    for i in range(40):
        item = {"type": "reasoning", "id": str(i), "content": ["RAW"], "summary": []}
        t.on_item_started(item)
        assert t.snapshot()["steps"][-1]["status"] == "in_progress"
        t.on_item_completed(item)
    assert t.snapshot()["steps"] == before
    assert t.snapshot()["activity_stats"]["reasoning"] == 40
    item = {"type": "reasoning", "id": "r"}
    t.on_item_started(item)
    t.on_reasoning_summary_delta("r", 0, "\n**Check")
    t.on_reasoning_summary_delta("r", 0, " syntax**\nmore")
    t.on_reasoning_summary_delta("r", 1, "next")
    assert t.snapshot()["steps"][-1]["target"] == "Check syntax"
    t.on_item_completed({**item, "summary": ["", "**Full summary**\nmore"]})
    assert t.snapshot()["steps"][-1]["target"] == "Full summary"
    assert sum(s["item_id"] == "r" for s in t.snapshot()["steps"]) == 1
    for phase in ("commentary", "partial_answer", None, "final_answer"):
        item = {"type": "agentMessage", "phase": phase, "id": str(phase)}
        t.on_item_started(item)
        t.on_agent_message_delta(item["id"], "Live ")
        t.on_agent_message_delta(item["id"], "preview")
        assert t.snapshot()["steps"][-1]["target"] == "Live preview"
        t.on_item_completed({**item, "text": "Complete"})
        assert t.snapshot()["steps"][-1]["action"] == ("final_answer" if phase == "final_answer" else "commentary")
    assert "RAW" not in json.dumps(t.snapshot())


def test_late_and_duplicate_completions():
    t = TurnProgressTracker()
    first = {"type": "commandExecution", "id": "first", "command": "pytest"}
    t.on_item_started(first)
    t.on_item_started(first)
    for i in range(25):
        t.on_item_completed({"type": "webSearch", "id": str(i), "query": "abc"})
    t.on_item_completed({**first, "exitCode": 2})
    snap = t.snapshot()
    t.on_item_completed(first)
    assert t.snapshot() == snap
    assert len(snap["steps"]) == 20 and len(t.snapshot(for_history=True)["steps"]) == 10
    stats = snap["activity_stats"]
    assert snap["step_count"] == stats["total_actions"] == 26
    assert stats["completed_actions"] == 25 and stats["failed_actions"] == 1
    t.on_item_started({"type": "commandExecution"})
    t.on_item_completed({"type": "commandExecution"})
    assert [s["item_id"] for s in t.snapshot()["steps"][-2:]] == [None, None]
    assert t.snapshot()["step_count"] == 28


def test_plan_replacement_truncation_and_free_text():
    t = TurnProgressTracker()
    assert t.snapshot()["plan_total"] == 0
    t.on_plan_updated([{"step": "inspect", "status": "inProgress"}], "start")
    assert t.snapshot()["plan"] == [{"step": "inspect", "status": "in_progress"}]
    t.on_plan_updated([{"step": str(i), "status": "pending" if i == 0 else "completed"} for i in range(30)], None)
    t.on_item_completed({"type": "plan", "text": "Proposal\nbody"})
    s = t.snapshot()
    assert s["steps"][0]["target"] == "Proposal"
    assert s["plan_explanation"] is None and s["plan_truncated"]
    assert (len(s["plan"]), s["plan_done"], s["plan_total"]) == (24, 29, 30)
    t.on_plan_updated([], "")
    assert not t.snapshot()["plan_truncated"] and t.snapshot()["plan_done"] == 0


def test_token_scopes_and_deduplication():
    t = TurnProgressTracker()
    raw = {"total": {"inputTokens": 30, "outputTokens": 10}, "last": {"totalTokens": 3}}
    t.on_token_usage(raw, False)
    assert t.snapshot()["token_usage"]["total_tokens"] == 40
    assert t.snapshot()["token_usage_scope"] == "turn"
    revision = t.snapshot()["progress_revision"]
    t.on_token_usage(raw, False)
    assert t.snapshot()["progress_revision"] == revision
    reused = TurnProgressTracker()
    reused.set_token_baseline(t.thread_total)
    reused.on_token_usage({"total": {"inputTokens": 42, "outputTokens": 11}}, True)
    assert reused.snapshot()["token_usage"]["total_tokens"] == 13
    assert reused.snapshot()["token_usage_scope"] == "turn"
    reused.on_token_usage(raw, True)
    assert reused.snapshot()["token_usage_scope"] == "last"
    assert reused.snapshot()["token_usage"]["total_tokens"] == 3
    unknown = TurnProgressTracker()
    unknown.on_token_usage(raw, True)
    assert unknown.snapshot()["token_usage_scope"] == "last"
    unknown.on_token_usage({"total": raw["total"]}, True)
    assert unknown.snapshot()["token_usage_scope"] == "thread"


def test_redaction_and_bounds():
    t = TurnProgressTracker()
    secret = ('Bearer RAW1 --token=RAW2 --api-key "RAW3 x" --password RAW4 KEY=RAW5 SECRET=RAW6 '
              'API_TOKEN=RAW7 PASSWORD=RAW8 https://user:RAW9@host/x ' + "a" * 500)
    t.on_plan_updated([{"step": secret, "status": "pending"}], secret)
    t.on_item_completed({"type": "commandExecution", "command": "tool " + secret, "aggregatedOutput": "RAW"})
    t.on_item_completed({"type": "fileChange", "changes": [{"path": "file", "kind": {"type": "add"}, "diff": "+RAW"}]})
    t.on_item_started({"type": "mcpToolCall", "tool": "x", "id": "a", "arguments": "RAW"})
    t.on_mcp_progress("a", secret)
    t.on_item_started({"type": "agentMessage", "id": "b"})
    for chunk in ("--password 'RAW", "123 RAW", "456' https://user:RAW", "RAW@host/x"):
        t.on_agent_message_delta("b", chunk)
    s = t.snapshot()
    assert "RAW" not in json.dumps(s)
    assert "[REDACTED]" in s["plan_explanation"]
    assert len(s["plan"][0]["step"]) == 200 and len(s["plan_explanation"]) == 240
    assert len(s["steps"][2]["detail"]) == 240
    assert all(len(row["label"]) <= 200 and len(row["target"] or "") <= 160 for row in s["steps"])


def test_telemetry_isolation_and_failure_history():
    with tempfile.TemporaryDirectory() as tmp:
        store = TelemetryStore(Path(tmp) / "calls.jsonl")
        cid = store.start_call(tool="codex_ask", model=None, reasoning_effort=None,
                               sandbox="read-only", cwd="", prompt="")
        t = TurnProgressTracker()
        t.on_plan_updated([{"step": "run", "status": "inProgress"}], "work")
        t.on_token_usage({"total": {"totalTokens": 22}}, False)
        for i in range(25):
            t.on_item_completed({"type": "commandExecution", "command": f"echo {i}"})
        original = t.snapshot()
        store.apply_progress_snapshot(cid, original)
        original["steps"].clear()

        def mutate(snapshot):
            snapshot["steps"][0].clear()
            snapshot["plan"][0].clear()
            snapshot["activity_stats"].clear()
            snapshot["stages_seen"].clear()
            snapshot["token_usage"].clear()

        def read(_):
            mutate(store.get_active_call(cid))
            mutate(store.get_snapshot()["active_calls"][0])

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(read, range(12)))
        record = store.finish_call(cid, status="failed", token_usage=None)
        expected = t.snapshot(for_history=True)
        assert all(record[key] == value for key, value in expected.items())
        store.apply_progress_snapshot(cid, original)
        assert store.get_active_call(cid) is None
        mutate(store.get_snapshot()["history"][0])
        assert store.get_snapshot()["history"][0] == record


def _make_client():
    tmp = tempfile.TemporaryDirectory()
    env_patch = patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": str(Path(tmp.name) / "calls.jsonl")})
    env_patch.start()
    instance = CodexAppServerClient(sys.executable)
    return instance, tmp, env_patch


def run_events(client, events, snapshots, *, reused=False):
    def request(method, params, **kwargs):
        assert method == "turn/start"
        queue = client._thread_queues["th"]
        for name, data in events:
            queue.put({"method": name, "params": data})
        return {"turn": {"id": "turn"}}

    meta = client._threads.setdefault("th", {})
    with patch.object(client, "_request", side_effect=request):
        return client._run_turn(
            "th", dict(meta), "test", "", "read-only", None, None, 10, time.monotonic(), None, None,
            thread_reused=reused, progress_snapshot_cb=snapshots.append,
        )


_DONE = ("turn/completed", {"turn": {"id": "turn", "status": "completed"}})
_ANSWER = ("item/completed", {"item": {
    "type": "agentMessage", "id": "a", "phase": "final_answer", "text": "Final\n\nanswer",
}})


def _run_turn_malformed_events_and_tracker_faults(client):
    snaps = []
    events = [
        ([], {}), ("item/started", []), ("item/completed", {"item": "bad"}),
        ("item/completed", {"item": {"type": "agentMessage", "text": ["bad"]}}),
        ("item/started", {"item": {"type": "fileChange", "changes": [None]}}),
        ("item/started", {"item": {"type": "commandExecution", "commandActions": [42]}}),
        ("turn/plan/updated", {"plan": [{}]}),
        ("thread/tokenUsage/updated", {"tokenUsage": {"total": {"inputTokens": {}}}}),
        ("item/reasoning/summaryTextDelta", {"delta": 5}),
        ("item/completed", {"item": {"type": "agentMessage", "text": "mid-turn"}}),
        _ANSWER, _DONE,
    ]
    assert run_events(client, events, snaps)["text"] == "Final\n\nanswer"
    assert snaps[-1]["steps"][-1]["action"] == "final_answer"
    with patch.object(TurnProgressTracker, "snapshot", side_effect=ValueError("broken")):
        assert run_events(client, [_ANSWER, _DONE], [])["text"] == "Final\n\nanswer"
    with patch("codex_mcp.client.TurnProgressTracker", side_effect=ValueError("broken")):
        assert run_events(client, [_ANSWER, _DONE], [])["text"] == "Final\n\nanswer"


def _run_turn_flushes_streams_without_assembling_deltas_as_answers(client):
    snaps = []
    events = [
        ("item/started", {"item": {"type": "reasoning", "id": "r"}}),
        ("item/reasoning/summaryTextDelta", {"itemId": "r", "summaryIndex": 0, "delta": "**Read**"}),
        ("item/completed", {"item": {"type": "reasoning", "id": "r"}}),
        ("item/started", {"item": {"type": "mcpToolCall", "tool": "fetch", "id": "m"}}),
        ("item/mcpToolCall/progress", {"itemId": "m", "message": "loading"}),
        ("item/completed", {"item": {"type": "mcpToolCall", "id": "m"}}),
        ("item/started", {"item": {"type": "agentMessage", "phase": "final_answer", "id": "a"}}),
        *[("item/agentMessage/delta", {"itemId": "a", "delta": "preview"}) for _ in range(30)],
        _ANSWER, _DONE,
    ]
    result = run_events(client, events, snaps)
    assert result["text"] == "Final\n\nanswer"
    assert len(snaps) < 12
    assert snaps[-1]["steps"][0]["target"] == "Read"
    assert snaps[-1]["steps"][1]["detail"] == "loading"
    assert snaps[-1]["steps"][2]["target"] == "Final"


def _run_turn_baseline_reuse_and_final_flush_on_error(client):
    def usage(n):
        return ("thread/tokenUsage/updated", {"tokenUsage": {"total": {"totalTokens": n}}})

    published = []
    first = run_events(client, [usage(100), usage(100), _ANSWER, _DONE], published)
    assert len([s for s in published if not s["steps"]]) == 1
    second = run_events(client, [usage(120), _ANSWER, _DONE], [], reused=True)
    assert first["token_usage"]["total_tokens"] == 100
    assert second["token_usage"]["total_tokens"] == 20
    snaps = []
    try:
        run_events(client, [
            ("thread/compacted", {}), usage(7),
            ("item/started", {"item": {"type": "agentMessage", "id": "m"}}),
            ("item/agentMessage/delta", {"itemId": "m", "delta": "unfinished"}),
            ("turn/completed", {"turn": {"status": "interrupted"}}),
        ], snaps, reused=True)
    except RuntimeError as exc:
        assert "interrupted" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError matching 'interrupted'")
    assert snaps[-1]["steps"][-1]["target"] == "unfinished"
    assert snaps[-1]["token_usage_scope"] == "thread"


def test_server_trims_oldest_steps_and_keeps_compact_text():
    data = {"job_id": "j", "status": "running", "steps": list(range(80)), "plan": list(range(30)),
            "step_count": 80, "plan_done": 28, "plan_total": 30, "current_stage": "editing",
            "summary": "x" * run_server.MAX_STRUCTURED_BYTES}
    small = run_server._bound_structured_content({"steps": data["steps"], "plan": data["plan"]})
    assert small["steps"] == data["steps"][-40:] and small["plan"] == data["plan"][:24]
    bounded = run_server._bound_structured_content(data)
    assert bounded["steps"] == list(range(40, 80))
    assert bounded["plan"] == list(range(24))
    assert (bounded["plan_done"], bounded["plan_total"]) == (28, 30)
    text = run_server._format_tool_output("codex_task_status", bounded)
    compact = json.loads(text.split("\n", 1)[1])
    assert "steps" not in compact and "plan" not in compact
    assert all(compact[k] == data[k] for k in ("plan_done", "plan_total", "step_count", "current_stage"))
    with patch.object(run_server, "MAX_STRUCTURED_BYTES", 150):
        reduced = run_server._bound_structured_content({"steps": list(range(100))})
    assert 0 < len(reduced["steps"]) < 40
    assert reduced["steps"][-1] == 99


def _run_review_round1_blocker_regressions(client):
    # Blocker 1: Broader secret formats redacted
    t = TurnProgressTracker()
    cmd = (
        'curl -H "X-API-Key: RAW_HEADER" -u alice:RAW_BASIC '
        '--access-token RAW_FLAG -d \'{"password": "RAW_JSON"}\' https://api.example.com'
    )
    t.on_item_completed({"type": "commandExecution", "command": cmd})
    dumped = json.dumps(t.snapshot())
    for leak in ("RAW_HEADER", "RAW_BASIC", "RAW_FLAG", "RAW_JSON"):
        assert leak not in dumped

    # Blocker 3: Bounded internal structures & oversized item_id capped
    tb = TurnProgressTracker()
    huge_id = "id_" + ("x" * 10000)
    tb.on_item_started({"type": "commandExecution", "id": huge_id, "command": "echo hi"})
    assert len(tb.snapshot()["steps"][0]["item_id"]) <= 128
    for i in range(160):
        tb.on_item_started({"type": "reasoning", "id": f"r_{i}"})
        for j in range(12):
            tb.on_reasoning_summary_delta(f"r_{i}", j, "chunk " * 20)
    assert len(tb._active) <= 128
    assert len(tb._buffers) <= 64
    assert all(len(v) <= 8 for v in tb._buffers.values())

    # Blocker 6: Compound search commands (rg && pytest) must fail on exitCode 1
    tc = TurnProgressTracker()
    tc.on_item_completed({"type": "commandExecution", "command": "rg needle && pytest", "exitCode": 1, "status": "failed"})
    assert tc.snapshot()["steps"][-1]["status"] == "failed"
    assert tc.snapshot()["activity_stats"]["failed_actions"] == 1
    assert tc.snapshot()["activity_stats"]["completed_actions"] == 0

    # Blocker 7: Declined / failed fileChange does NOT increment files_touched or edits
    tf = TurnProgressTracker(cwd="/repo")
    tf.on_item_started({"type": "fileChange", "id": "fc1", "changes": [{"path": "/repo/a.py", "kind": {"type": "update"}, "diff": "+1"}]})
    assert tf.snapshot()["activity_stats"]["files_touched"] == 0
    tf.on_item_completed({"type": "fileChange", "id": "fc1", "status": "declined", "changes": [{"path": "/repo/a.py", "kind": {"type": "update"}, "diff": "+1"}]})
    assert tf.snapshot()["activity_stats"]["files_touched"] == 0
    assert tf.snapshot()["activity_stats"]["edits"] == 0
    assert tf.snapshot()["activity_stats"]["failed_actions"] == 1

    # Blocker 9: Technical ** (glob / power) preserved verbatim in agentMessage & plan
    th = TurnProgressTracker()
    th.on_item_completed({"type": "agentMessage", "phase": "final_answer", "text": "Use **/*.py or a ** b."})
    th.on_item_completed({"type": "plan", "text": "Match **/*.ts files"})
    th.on_item_completed({"type": "reasoning", "summary": ["**Check glob** **/*.py"]})
    sn = th.snapshot()
    assert sn["steps"][0]["target"] == "Use **/*.py or a ** b."
    assert sn["steps"][1]["target"] == "Match **/*.ts files"
    assert "**/*.py" in sn["steps"][2]["target"]

    # Blocker 2: Failing final progress_snapshot_cb in finally never overwrites completed turn result
    calls = {"n": 0}

    def bad_final_cb(_snap):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise ValueError("ui final callback failed")

    def request(method, params, **kwargs):
        queue = client._thread_queues["th"]
        queue.put({"method": "item/completed", "params": {"item": {"type": "agentMessage", "id": "a", "phase": "final_answer", "text": "OK"}}})
        queue.put({"method": "turn/completed", "params": {"turn": {"id": "turn", "status": "completed"}}})
        return {"turn": {"id": "turn"}}

    client._threads.setdefault("th", {})
    with patch.object(client, "_request", side_effect=request):
        res = client._run_turn(
            "th", {}, "test", "", "read-only", None, None, 10, time.monotonic(), None, None,
            progress_snapshot_cb=bad_final_cb,
        )
    assert res["text"] == "OK" and calls["n"] >= 2

    # Blocker 10 & 11: Session-scope profile activation requires session_key, strict bool, and ambiguous delete rejected
    for fn, pattern in (
        (lambda: client.manage_profiles(action="activate", profile_id="software_engineering", scope="session", session_key=None), "session_key is required"),
        (lambda: run_server._call_tool(client, "agy-codex-profiles", {"action": "activate", "profile_id": "software_engineering", "enable_codex": "false"}), "boolean"),
    ):
        try:
            fn()
        except ValueError as exc:
            assert pattern in str(exc), f"Expected {pattern!r} in {exc!r}"
        else:
            raise AssertionError(f"Expected ValueError matching {pattern!r}")
    with patch.object(client.profile_store, "list_profiles", return_value=[
        {"id": "acme_a", "name": "Acme A", "name_zh": "Acme A"},
        {"id": "acme_b", "name": "Acme B", "name_zh": "Acme B"},
    ]):
        try:
            client.manage_profiles(action="delete", query="Acme")
        except ValueError as exc:
            assert "Ambiguous profile query" in str(exc)
        else:
            raise AssertionError("Expected ValueError matching 'Ambiguous profile query'")


class TestProgress(unittest.TestCase):
    def _with_client(self, fn):
        client, tmp, env_patch = _make_client()
        try:
            fn(client)
        finally:
            client.shutdown()
            env_patch.stop()
            tmp.cleanup()

    def test_command_classification(self):
        for command, action in _COMMAND_CLASSIFICATION_CASES:
            with self.subTest(command=command):
                _check_command_classification(command, action)

    def test_windows_paths_actions_and_status(self):
        test_windows_paths_actions_and_status()

    def test_file_changes_and_stage_order(self):
        test_file_changes_and_stage_order()

    def test_tools_and_other_items(self):
        test_tools_and_other_items()

    def test_reasoning_and_message_streams_do_not_displace_tools(self):
        test_reasoning_and_message_streams_do_not_displace_tools()

    def test_late_and_duplicate_completions(self):
        test_late_and_duplicate_completions()

    def test_plan_replacement_truncation_and_free_text(self):
        test_plan_replacement_truncation_and_free_text()

    def test_token_scopes_and_deduplication(self):
        test_token_scopes_and_deduplication()

    def test_redaction_and_bounds(self):
        test_redaction_and_bounds()

    def test_telemetry_isolation_and_failure_history(self):
        test_telemetry_isolation_and_failure_history()

    def test_turn_malformed_events_and_tracker_faults(self):
        self._with_client(_run_turn_malformed_events_and_tracker_faults)

    def test_turn_flushes_streams_without_assembling_deltas_as_answers(self):
        self._with_client(_run_turn_flushes_streams_without_assembling_deltas_as_answers)

    def test_turn_baseline_reuse_and_final_flush_on_error(self):
        self._with_client(_run_turn_baseline_reuse_and_final_flush_on_error)

    def test_server_trims_oldest_steps_and_keeps_compact_text(self):
        test_server_trims_oldest_steps_and_keeps_compact_text()

    def test_review_round1_blocker_regressions(self):
        self._with_client(_run_review_round1_blocker_regressions)
