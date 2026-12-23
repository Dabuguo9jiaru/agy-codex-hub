from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from codex_mcp import agy_sessions
from codex_mcp.agy_sessions import inspect_conversation_states, resolve_session_titles
from codex_mcp.client import CodexAppServerClient
import run_server


FIRST = "a1000000-0000-0000-0000-000000000001"
SECOND = "a1000000-0000-0000-0000-000000000002"
THIRD = "a1000000-0000-0000-0000-000000000003"
FOURTH = "a1000000-0000-0000-0000-000000000004"
FIFTH = "a1000000-0000-0000-0000-000000000005"


class AntigravityFixture(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = temp / "agy # data"
        self.root.mkdir()
        (self.root / "annotations").mkdir()
        self.db_path = self.root / "conversation_summaries.db"
        self.enterContext(mock.patch.dict(os.environ, {
            "AGY_APP_DATA_DIR": str(self.root),
            "CODEX_TELEMETRY_FILE": str(temp / "telemetry.jsonl"),
        }))

    def create_db(self, summaries=(), chunks=()):
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT)")
            db.execute("CREATE VIRTUAL TABLE conversations_fts USING fts5(conversation_id, chunk_index, archived)")
            db.executemany("INSERT INTO conversation_summaries VALUES (?, ?, ?)", summaries)
            db.executemany("INSERT INTO conversations_fts VALUES (?, ?, ?)", chunks)

    def annotation(self, cid, text):
        (self.root / "annotations" / f"{cid}.pbtxt").write_text(text, encoding="utf-8")


class TestAntigravitySessionMetadata(AntigravityFixture):
    def test_title_precedence_sanitization_and_unescaping(self):
        self.create_db([
            (FIRST, "DB title", "unused preview"),
            (SECOND, "  Summary\n\t title ", "unused preview"),
            (THIRD, " \n ", f" Preview\t {'x' * 90} "),
            (FOURTH, None, " "),
        ])
        self.annotation(FIRST, r'title:"  Say \"hello\"\n\t to \u4e16\u754c  "')
        self.annotation(SECOND, 'title:" \t "')
        self.annotation(FIFTH, r'title:"Caf\303\251"')
        self.assertEqual(resolve_session_titles(iter([FIRST, SECOND.upper(), THIRD, FOURTH, FIFTH])), {
            FIRST: 'Say "hello" to 世界',
            SECOND.upper(): "Summary title",
            THIRD: f"Preview {'x' * 72}",
            FIFTH: "Café",
        })

    def test_invalid_ids_do_not_touch_app_data(self):
        keys = ["conv-1", "chat:session", "../" + FIRST, FIRST + "\n", ""]
        with mock.patch.object(agy_sessions, "_app_data_dir", side_effect=AssertionError("disk access")):
            self.assertEqual(resolve_session_titles(keys), {})
            self.assertEqual(inspect_conversation_states(keys), {
                key: {"state": "unknown", "title": None} for key in keys
            })

    def test_annotation_is_read_without_database_and_only_within_limit(self):
        self.annotation(FIRST, 'title:"Annotation only" archived: true')
        self.annotation(SECOND, ' ' * (16 * 1024) + 'title:"Beyond the limit" archived: true')
        self.assertEqual(resolve_session_titles([FIRST, SECOND, THIRD]), {FIRST: "Annotation only"})
        self.assertFalse(self.db_path.exists())
        self.assertEqual(inspect_conversation_states([FIRST, SECOND]), {
            FIRST: {"state": "archived", "title": "Annotation only"},
            SECOND: {"state": "unknown", "title": None},
        })

    def test_state_prefers_archive_and_checks_only_fts_summary_chunks(self):
        self.create_db(
            [(FIRST, "Summary", None), (SECOND, "Older", None)],
            [(FIRST, 0, 1), (SECOND, -1, 1)],
        )
        self.annotation(THIRD, 'archived: true title:"Archived annotation"')
        self.annotation(FOURTH, 'title:"Use archived:true as an example"')
        conversations = self.root / "conversations"
        conversations.mkdir()
        (conversations / f"{SECOND}.pb").touch()
        (conversations / f"{FOURTH.upper()}.pb").touch()
        self.assertEqual(inspect_conversation_states([FIRST, SECOND, THIRD, FOURTH.upper(), FIFTH]), {
            FIRST: {"state": "active", "title": "Summary"},
            SECOND: {"state": "archived", "title": "Older"},
            THIRD: {"state": "archived", "title": "Archived annotation"},
            FOURTH.upper(): {"state": "active", "title": "Use archived:true as an example"},
            FIFTH: {"state": "deleted", "title": None},
        })

    def test_deletion_requires_readable_db_conversations_directory_and_no_brain(self):
        def state():
            return inspect_conversation_states([FIRST])[FIRST]["state"]

        self.create_db()
        self.assertEqual(state(), "unknown")
        (self.root / "conversations").mkdir()
        brain = self.root / "brain" / FIRST
        brain.mkdir(parents=True)
        self.assertEqual(state(), "unknown")
        brain.rmdir()
        self.assertEqual(state(), "deleted")
        with closing(sqlite3.connect(self.db_path)) as db:
            db.execute("BEGIN EXCLUSIVE")
            self.assertEqual(state(), "unknown")
        self.db_path.unlink()
        self.assertEqual(state(), "unknown")
        self.db_path.write_bytes(b"not a SQLite database")
        self.assertEqual(state(), "unknown")

    def test_transient_filesystem_or_fts_error_forbids_deletion(self):
        self.create_db()
        (self.root / "conversations").mkdir()
        original_stat = agy_sessions._stat

        def inaccessible_brain(path):
            if path == self.root / "brain" / FIRST:
                raise PermissionError("temporarily inaccessible")
            return original_stat(path)

        with mock.patch.object(agy_sessions, "_stat", side_effect=inaccessible_brain):
            self.assertEqual(inspect_conversation_states([FIRST])[FIRST]["state"], "unknown")
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("DROP TABLE conversations_fts")
        self.assertEqual(inspect_conversation_states([FIRST])[FIRST]["state"], "unknown")

    def test_title_cache_reuses_unchanged_db_and_refreshes_after_update(self):
        self.create_db([(FIRST, "Before", None)])
        with mock.patch.object(agy_sessions.sqlite3, "connect", wraps=sqlite3.connect) as connect:
            self.assertEqual(resolve_session_titles([FIRST]), {FIRST: "Before"})
            self.assertEqual(resolve_session_titles([FIRST]), {FIRST: "Before"})
            connect.assert_called_once_with(f"{self.db_path.as_uri()}?mode=ro", uri=True, timeout=0.2)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("UPDATE conversation_summaries SET title = 'After'")
        db_stat = self.db_path.stat()
        os.utime(self.db_path, ns=(db_stat.st_atime_ns, db_stat.st_mtime_ns + 1_000_000_000))
        self.assertEqual(resolve_session_titles([FIRST]), {FIRST: "After"})


class TestThreadLifecycle(AntigravityFixture):
    def setUp(self):
        super().setUp()
        codex_home = self.root / "codex-home"
        codex_home.mkdir()
        (codex_home / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
        self.enterContext(mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}))
        self.client = CodexAppServerClient()
        self.addCleanup(self.client.shutdown)
        self.client.set_prefs({"codex_enabled": True})
        (self.root / "conversations").mkdir()

    def track(self, tid, key, last_used=None):
        self.client._threads[tid] = {"thread_id": tid, "session_key": key, "last_used": last_used}
        self.client._thread_locks[tid] = threading.RLock()

    def test_list_prunes_idle_deleted_and_sorts_remaining_threads(self):
        self.create_db([(FIRST, "Active title", None)], [(SECOND, -1, 1)])
        self.annotation(SECOND, 'title:"Archived title"')
        self.track("z-active", FIRST, 4)
        self.track("a-archived", SECOND, 4)
        self.track("idle-deleted", THIRD, 8)
        self.track("busy-deleted", THIRD, 2)
        self.track("unbound", "chat:1")

        with self.client._thread_turn_lock("busy-deleted"):
            result = self.client.manage_threads("list")
            self.assertIn("busy-deleted", self.client._thread_locks)
        self.assertNotIn("idle-deleted", self.client._thread_locks)
        self.assertEqual(result["count"], 4)
        self.assertEqual(result["archived_count"], 1)
        self.assertEqual(result["auto_pruned_deleted"], 1)
        self.assertEqual([
            (t["thread_id"], t["session_key"], t["session_title"], t["conversation_state"])
            for t in result["threads"]
        ], [
            ("a-archived", SECOND, "Archived title", "archived"),
            ("z-active", FIRST, "Active title", "active"),
            ("busy-deleted", THIRD, None, "unknown"),
            ("unbound", "chat:1", None, "unknown"),
        ])
        self.assertEqual(self.client.manage_threads("list")["auto_pruned_deleted"], 1)

    def test_explicit_prune_removes_only_idle_archived_and_deleted(self):
        self.create_db([(FIRST, None, None)], [(SECOND, -1, 1)])
        self.track("active", FIRST)
        self.track("archived", SECOND)
        self.track("busy-archived", SECOND)
        self.track("deleted", THIRD)
        self.track("unknown", "conv-123")
        with self.client._thread_turn_lock("busy-archived"):
            self.assertEqual(self.client.manage_threads("prune_archived"), {
                "action": "prune_archived", "pruned_count": 2, "pruned_thread_ids": ["archived", "deleted"],
            })
        remaining = {"active", "busy-archived", "unknown"}
        self.assertEqual(set(self.client._threads), remaining)
        self.assertEqual(set(self.client._thread_locks), remaining)

    def test_inspection_does_not_hold_client_locks_or_prune_replaced_entry(self):
        self.track("replaced", FIRST)
        self.track("non-uuid", "chat:1")

        def inspect(keys):
            self.assertEqual(keys, {FIRST})
            self.assertTrue(self.client._lifecycle_lock.acquire(blocking=False))
            self.client._lifecycle_lock.release()
            self.assertTrue(self.client._state_lock.acquire(blocking=False))
            try:
                self.client._threads["replaced"] = {"thread_id": "replaced", "session_key": SECOND}
            finally:
                self.client._state_lock.release()
            return {FIRST: {"state": "deleted", "title": None}}

        with mock.patch("codex_mcp.client.inspect_conversation_states", side_effect=inspect):
            result = self.client.manage_threads("list")
        self.assertEqual(result["auto_pruned_deleted"], 0)
        self.assertIn("replaced", self.client._threads)

    def test_ask_and_background_task_track_session_keys_when_starting_or_resuming(self):
        self.create_db([(SECOND, "Active", None)])

        def rpc(method, params, **kwargs):
            if method in ("thread/start", "thread/resume"):
                return {"thread": {"id": "new"}, "cwd": str(self.root), "sandbox": "readOnly"}
            self.assertEqual(method, "turn/start")
            self.assertIn(params["threadId"], {
                thread["thread_id"] for thread in self.client.manage_threads("list")["threads"]
            })
            queue = self.client._thread_queues[params["threadId"]]
            queue.put({"method": "item/completed", "params": {"item": {"type": "agentMessage", "text": "Done"}}})
            queue.put({"method": "turn/completed", "params": {"turn": {"id": "turn", "status": "completed"}}})
            return {"turn": {"id": "turn"}}

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", side_effect=rpc),
        ):
            self.client.ask(prompt="Start", cwd=str(self.root), session_key=FIRST)
            self.assertEqual(self.client._threads["new"]["session_key"], FIRST)
            self.client.ask(prompt="Rebind", thread_id="new", session_key=SECOND)
            self.client.ask(prompt="Continue", thread_id="new")
            self.assertEqual(self.client._threads["new"]["session_key"], SECOND)
            job = self.client.start_task(
                prompt="Resume saved", cwd=str(self.root), sandbox="read-only", thread_id="saved", session_key=THIRD,
            )
            self.assertEqual(self.client.task_status(job["job_id"], wait_sec=5)["status"], "completed")
            self.assertEqual(self.client._threads["saved"]["session_key"], THIRD)

    def test_truncated_annotation_and_brain_file_never_false_delete(self):
        self.create_db([(FIRST, "Active", None)])
        (self.root / "annotations").mkdir(exist_ok=True)
        long_ann = 'title:"Long"\n' + ("# pad\n" * 4000) + "archived: true\n"
        (self.root / "annotations" / f"{SECOND}.pbtxt").write_text(long_ann, encoding="utf-8")
        (self.root / "brain").mkdir(exist_ok=True)
        (self.root / "brain" / THIRD).write_text("marker", encoding="utf-8")
        states = inspect_conversation_states([SECOND, THIRD])
        self.assertEqual(states[SECOND]["state"], "unknown")
        self.assertEqual(states[THIRD]["state"], "unknown")

    def test_remote_active_turn_is_never_pruned_after_timeout_lock_release(self):
        self.create_db([(FIRST, "Active", None)])
        self.track("timed-out-deleted", THIRD)
        self.client._threads["timed-out-deleted"]["active_turn_id"] = "turn-live-1"
        res = self.client.manage_threads("list")
        self.assertEqual(res["auto_pruned_deleted"], 0)
        self.assertIn("timed-out-deleted", self.client._threads)
        self.assertNotIn("active_turn_id", res["threads"][0])
        self.assertEqual(self.client.manage_threads("prune_archived")["pruned_count"], 0)

    def test_telemetry_resolves_only_sessions_in_the_snapshot(self):
        self.create_db([(FIRST, "Active", None), (SECOND, "History", None), (THIRD, "Outside limit", None)])
        self.assertEqual(self.client.get_telemetry()["session_titles"], {})

        def start(key):
            return self.client.telemetry.start_call(
                tool="codex_ask", cwd=str(self.root), sandbox="read-only", prompt="Test",
                model=None, reasoning_effort=None, session_key=key,
            )

        self.client.telemetry.finish_call(start(THIRD), status="completed")
        self.client.telemetry.finish_call(start(SECOND), status="completed")
        start(FIRST)
        start("chat:1")
        self.assertEqual(self.client.get_telemetry(limit=1)["session_titles"], {FIRST: "Active", SECOND: "History"})
        self.assertEqual(self.client.get_telemetry(session_key=FIRST, session_only=True)["session_titles"], {
            FIRST: "Active",
        })

    def test_thread_tool_schemas_accept_prune_archived(self):
        names = {"codex-manage-threads", "codex-app-threads"}
        tools = {tool["name"]: tool for tool in run_server.TOOLS}
        for name in names:
            self.assertIn("prune_archived", tools[name]["inputSchema"]["properties"]["action"]["enum"])
        self.assertIn("AGY-Codex Hub", tools["agy-codex-open-monitor"]["description"])
