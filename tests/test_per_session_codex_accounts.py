"""Comprehensive tests for per-conversation Codex account binding and isolated parallel execution."""

from __future__ import annotations

import json
import os
from pathlib import Path
from queue import Queue
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import run_server
from codex_mcp.account_runtime import AccountRuntimeRegistry
from codex_mcp.client import CodexAppServerClient, QuotaBlockedError
from codex_mcp.pi_runner import PiThreadStore, run_pi_turn
from codex_mcp.prefs import adopt_session_override, count_pinned_sessions_by_account, read_prefs, write_prefs


def _write_auth(home: Path, email: str, sub: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    auth = {
        "email": email,
        "account_id": sub,
        "tokens": {"access_token": f"tok-{sub}", "refresh_token": f"ref-{sub}"},
    }
    (home / "auth.json").write_text(json.dumps(auth), encoding="utf-8")


class _FakeAppServerProc:
    """In-memory stdio JSON-RPC app-server double for deterministic concurrency tests."""

    def __init__(
        self,
        *,
        account_email: str,
        codex_home: str,
        barrier: threading.Barrier | None = None,
        crash_on_turn: bool = False,
        quota_payload: dict | None = None,
    ) -> None:
        self.account_email = account_email
        self.codex_home = codex_home
        self._barrier = barrier
        self._crash_on_turn = crash_on_turn
        self._quota_payload = quota_payload
        self._out_q: Queue[str | None] = Queue()
        self._closed = False
        self._rc: int | None = None
        self._thread_seq = 0
        self.stdin = _FakeStdin(self._on_line)
        self.stdout = _FakeStdout(self._out_q)
        self.stderr = _FakeStderr()

    def _emit(self, obj: dict) -> None:
        if not self._closed:
            self._out_q.put(json.dumps(obj) + "\n")

    def _on_line(self, line: str) -> None:
        msg = json.loads(line)
        method = msg.get("method")
        req_id = msg.get("id")
        if method == "initialize":
            self._emit({"id": req_id, "result": {"userAgent": "codex_mcp/test"}})
        elif method == "initialized":
            return
        elif method == "account/read":
            self._emit({"id": req_id, "result": {"account": {"type": "chatgpt", "email": self.account_email, "planType": "plus"}}})
        elif method == "account/rateLimits/read":
            rl = self._quota_payload or {
                "rateLimits": {
                    "planType": "plus",
                    "primary": {"usedPercent": 15, "windowDurationMins": 300, "resetsAt": int(time.time()) + 3600},
                    "secondary": {"usedPercent": 20, "windowDurationMins": 10080, "resetsAt": int(time.time()) + 86400},
                },
                "rateLimitResetCredits": {"availableCount": 1, "credits": []},
            }
            self._emit({"id": req_id, "result": rl})
        elif method == "account/rateLimitResetCredit/consume":
            self._emit({"id": req_id, "result": {"outcome": "reset"}})
        elif method == "model/list":
            self._emit({"id": req_id, "result": {"data": [{"id": "gpt-6.3-astra", "isDefault": True}]}})
        elif method == "thread/start":
            self._thread_seq += 1
            tid = f"thr_{self.account_email.split('@')[0]}_{self._thread_seq}"
            cwd = (msg.get("params") or {}).get("cwd") or "."
            sb = (msg.get("params") or {}).get("sandbox") or "read-only"
            self._emit({"id": req_id, "result": {"thread": {"id": tid, "cwd": cwd}, "cwd": cwd, "sandbox": sb, "model": "gpt-6.3-astra"}})
        elif method == "turn/start":
            params = msg.get("params") or {}
            tid = params["threadId"]
            turn_id = f"turn_{tid}"
            # Run turn handling on a worker thread so both fake servers can synchronize on Barrier concurrently.
            threading.Thread(target=self._handle_turn, args=(req_id, tid, turn_id), daemon=True).start()
        elif method == "turn/interrupt":
            self._emit({"id": req_id, "result": {}})

    def _handle_turn(self, req_id: int, tid: str, turn_id: str) -> None:
        if self._barrier is not None:
            self._barrier.wait(timeout=5.0)
        if self._crash_on_turn:
            self._rc = 1
            self._closed = True
            self._out_q.put(None)
            return
        self._emit({"id": req_id, "result": {"turn": {"id": turn_id}}})
        self._emit({
            "method": "item/completed",
            "params": {
                "threadId": tid,
                "turnId": turn_id,
                "item": {"type": "agentMessage", "phase": "final_answer", "text": f"reply-from:{self.account_email}:{self.codex_home}"},
            },
        })
        self._emit({
            "method": "turn/completed",
            "params": {"threadId": tid, "turnId": turn_id, "turn": {"id": turn_id, "status": "completed"}},
        })

    def poll(self) -> int | None:
        return self._rc

    def terminate(self) -> None:
        self._rc = 0
        self._closed = True
        self._out_q.put(None)

    def kill(self) -> None:
        self.terminate()

    def wait(self, timeout: float | None = None) -> int:
        return self._rc if self._rc is not None else 0


class _FakeStdin:
    def __init__(self, handler) -> None:
        self._handler = handler
        self._buf = ""

    def write(self, data: str) -> int:
        self._buf += data
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self._handler(line)
        return len(data)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None


class _FakeStdout:
    def __init__(self, q: Queue[str | None]) -> None:
        self._q = q

    def __iter__(self):
        while True:
            item = self._q.get()
            if item is None:
                break
            yield item

    def close(self) -> None:
        return None


class _FakeStderr:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def __iter__(self):
        return iter(())


class TestPerSessionCodexAccounts(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cwd = str(self.root / "repo")
        Path(self.cwd).mkdir(parents=True, exist_ok=True)
        self.home_default = self.root / "home_default"
        self.home_work = self.root / "home_work"
        self.home_personal = self.root / "home_personal"
        _write_auth(self.home_default, "default@example.com", "sub_default")
        _write_auth(self.home_work, "work@example.com", "sub_work")
        _write_auth(self.home_personal, "personal@example.com", "sub_personal")

        self.telemetry_path = self.root / "state" / "telemetry.jsonl"
        self.decisions_db = self.root / "state" / "decisions.db"
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "CODEX_TELEMETRY_FILE": str(self.telemetry_path),
                "CODEX_QUOTA_DECISIONS_DB": str(self.decisions_db),
                "CODEX_ALLOW_API_KEY": "0",
            },
            clear=False,
        )
        self._env_patch.start()
        self.client = CodexAppServerClient(sys.executable)
        self.addCleanup(self.client.shutdown)
        self.addCleanup(self._env_patch.stop)
        self.addCleanup(self._tmp.cleanup)

        self.client.set_prefs({
            "codex_enabled": True,
            "account_rotation_enabled": True,
            "quota_guard_5h_min_remaining_percent": 5,
            "codex_accounts": [
                {"id": "default", "label": "Default", "codex_home": str(self.home_default), "enabled": True, "priority": 1},
                {"id": "work", "label": "Work", "codex_home": str(self.home_work), "enabled": True, "priority": 2},
                {"id": "personal", "label": "Personal", "codex_home": str(self.home_personal), "enabled": True, "priority": 3},
            ],
        })

    def test_binding_validation_persistence_adoption_and_fail_loud(self) -> None:
        # Global update without session_key must fail loud.
        with self.assertRaisesRegex(ValueError, "session_key"):
            self.client.set_prefs({"codex_account_id": "work"})
        # Unknown, __next__, and disabled account IDs must fail loud.
        with self.assertRaisesRegex(ValueError, "Unknown Codex account"):
            self.client.set_prefs({"codex_account_id": "ghost"}, session_key="chat:s1")
        with self.assertRaisesRegex(ValueError, "invalid account id"):
            self.client.set_prefs({"codex_account_id": "__next__"}, session_key="chat:s1")

        self.client.set_account_enabled("personal", False)
        with self.assertRaisesRegex(ValueError, "disabled"):
            self.client.set_prefs({"codex_account_id": "personal"}, session_key="chat:s1")
        self.client.set_account_enabled("personal", True)

        # Pin chat:s1 to work and chat:s2 to personal; chat:s3 follows global default.
        p1 = self.client.set_prefs({"codex_account_id": "work"}, session_key="chat:s1")
        self.assertEqual(p1["codex_account_id"], "work")
        self.assertFalse(p1["has_policy_override"])
        self.assertEqual(p1["session_override_keys"], ["codex_account_id"])
        self.client.set_prefs({"codex_account_id": "personal"}, session_key="chat:s2")
        self.assertEqual(count_pinned_sessions_by_account(self.client._prefs_path), {"work": 1, "personal": 1})

        # Global prefs dict must stay clean (no codex_account_id leaked into global prefs).
        self.assertNotIn("codex_account_id", read_prefs(self.client._prefs_path))

        # Accounts status includes pinned_session_count and per-session account_binding.
        status_s1 = run_server._call_tool(self.client, "codex-app-accounts-status", {"session_key": "chat:s1"})
        self.assertEqual(status_s1["account_binding"]["mode"], "pinned")
        self.assertEqual(status_s1["account_binding"]["effective_account_id"], "work")
        self.assertEqual(status_s1["account_binding"]["global_active_account_id"], "default")
        by_id = {a["id"]: a for a in status_s1["accounts"]}
        self.assertEqual(by_id["work"]["pinned_session_count"], 1)
        self.assertEqual(by_id["personal"]["pinned_session_count"], 1)
        self.assertEqual(by_id["default"]["pinned_session_count"], 0)

        # Adoption migrates temporary conv-* pin, and fails loud on conflict.
        self.client.set_prefs({"codex_account_id": "work"}, session_key="conv-temp-1")
        adopted = adopt_session_override(self.client._prefs_path, source_key="conv-temp-1", target_key="chat:adopted")
        self.assertEqual(adopted["codex_account_id"], "work")

        self.client.set_prefs({"codex_account_id": "personal"}, session_key="conv-temp-2")
        with self.assertRaisesRegex(ValueError, "CODEX_ACCOUNT_BINDING_CONFLICT"):
            adopt_session_override(self.client._prefs_path, source_key="conv-temp-2", target_key="chat:adopted")

        # Disabling a pinned account makes binding status='disabled' and execution fail loud (never falls back!).
        self.client.set_account_enabled("work", False)
        b_disabled = self.client.get_account_binding("chat:s1")
        self.assertEqual(b_disabled["status"], "disabled")
        with self.assertRaisesRegex(RuntimeError, "CODEX_PINNED_ACCOUNT_UNAVAILABLE"):
            self.client.ask(prompt="hello", cwd=self.cwd, session_key="chat:s1")

        # Unpinning removes override cleanly.
        self.client.set_account_enabled("work", True)
        unpinned = self.client.set_prefs({"codex_account_id": None}, session_key="chat:s1")
        self.assertNotIn("codex_account_id", unpinned)
        self.assertFalse(unpinned["has_session_override"])
        self.assertEqual(self.client.get_account_binding("chat:s1")["mode"], "follow_global")

    def test_true_parallel_official_app_server_execution_across_pinned_accounts(self) -> None:
        self.client.set_prefs({"codex_account_id": "work", "execution_engine": "codex"}, session_key="chat:work")
        self.client.set_prefs({"codex_account_id": "personal", "execution_engine": "codex"}, session_key="chat:personal")

        barrier = threading.Barrier(2)
        spawned_homes: list[str] = []
        import subprocess as _sp
        real_popen = _sp.Popen

        def fake_popen(cmd, **kwargs):
            if not (isinstance(cmd, list) and "app-server" in cmd):
                return real_popen(cmd, **kwargs)
            env = kwargs.get("env") or {}
            home = env.get("CODEX_HOME", "")
            spawned_homes.append(home)
            email = "work@example.com" if "home_work" in home else "personal@example.com"
            return _FakeAppServerProc(account_email=email, codex_home=home, barrier=barrier)

        results: dict[str, dict] = {}
        errors: list[BaseException] = []

        def worker(sk: str) -> None:
            try:
                results[sk] = self.client.ask(prompt=f"ping-{sk}", cwd=self.cwd, session_key=sk)
            except BaseException as exc:
                errors.append(exc)

        with mock.patch("codex_mcp.client.subprocess.Popen", side_effect=fake_popen):
            t1 = threading.Thread(target=worker, args=("chat:work",))
            t2 = threading.Thread(target=worker, args=("chat:personal",))
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

        self.assertEqual(errors, [])
        self.assertIn("work@example.com", results["chat:work"]["text"])
        self.assertEqual(results["chat:work"]["account_id"], "work")
        self.assertEqual(results["chat:work"]["binding_mode"], "pinned")
        self.assertIn("personal@example.com", results["chat:personal"]["text"])
        self.assertEqual(results["chat:personal"]["account_id"], "personal")
        self.assertEqual(results["chat:personal"]["binding_mode"], "pinned")
        self.assertEqual(len(spawned_homes), 2)
        self.assertNotEqual(spawned_homes[0], spawned_homes[1])

        # Verify thread ownership enforcement across official Codex threads!
        work_tid = results["chat:work"]["thread_id"]
        with self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"):
            self.client.ask(prompt="steal", cwd=self.cwd, thread_id=work_tid, session_key="chat:personal")

        # Verify manage_threads account filtering & scoped reset!
        work_threads = self.client.manage_threads("list", account_id="work")["threads"]
        self.assertEqual([t["thread_id"] for t in work_threads], [work_tid])
        self.assertEqual(work_threads[0]["account_id"], "work")

        self.client.manage_threads("reset", account_id="work")
        self.assertEqual(self.client.manage_threads("list", account_id="work")["count"], 0)
        self.assertEqual(self.client.manage_threads("list", account_id="personal")["count"], 1)

        # Verify telemetry recorded per-call account_id and binding_mode!
        hist = self.client.telemetry.get_snapshot(limit=10)["history"]
        by_sk = {h["session_key"]: h for h in hist}
        self.assertEqual(by_sk["chat:work"]["account_id"], "work")
        self.assertEqual(by_sk["chat:work"]["binding_mode"], "pinned")
        self.assertEqual(by_sk["chat:personal"]["account_id"], "personal")
        self.assertEqual(by_sk["chat:personal"]["binding_mode"], "pinned")

    def test_one_account_crash_does_not_disrupt_other_pinned_account(self) -> None:
        self.client.set_prefs({"codex_account_id": "work", "execution_engine": "codex"}, session_key="chat:work")
        self.client.set_prefs({"codex_account_id": "personal", "execution_engine": "codex"}, session_key="chat:personal")
        barrier = threading.Barrier(2)
        import subprocess as _sp
        real_popen = _sp.Popen

        def fake_popen(cmd, **kwargs):
            if not (isinstance(cmd, list) and "app-server" in cmd):
                return real_popen(cmd, **kwargs)
            home = (kwargs.get("env") or {}).get("CODEX_HOME", "")
            is_work = "home_work" in home
            return _FakeAppServerProc(
                account_email="work@example.com" if is_work else "personal@example.com",
                codex_home=home,
                barrier=barrier,
                crash_on_turn=is_work,
            )

        out: dict[str, object] = {}

        def run_one(sk: str) -> None:
            try:
                out[sk] = self.client.ask(prompt="go", cwd=self.cwd, session_key=sk)
            except Exception as exc:
                out[sk] = exc

        with mock.patch("codex_mcp.client.subprocess.Popen", side_effect=fake_popen):
            t1 = threading.Thread(target=run_one, args=("chat:work",))
            t2 = threading.Thread(target=run_one, args=("chat:personal",))
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

        self.assertIsInstance(out["chat:work"], RuntimeError)
        self.assertIsInstance(out["chat:personal"], dict)
        self.assertEqual(out["chat:personal"]["account_id"], "personal")

    def test_true_parallel_pi_agent_and_thread_account_mismatch(self) -> None:
        self.client.set_prefs({"codex_account_id": "work", "execution_engine": "pi"}, session_key="chat:pi_w")
        self.client.set_prefs({"codex_account_id": "personal", "execution_engine": "pi"}, session_key="chat:pi_p")
        barrier = threading.Barrier(2)
        seen: dict[str, tuple[str, str]] = {}

        def fake_run_pi_turn(**kwargs):
            barrier.wait(timeout=5.0)
            aid = kwargs["account_id"]
            home = str(kwargs["codex_home"])
            seen[kwargs["session_key"]] = (aid, home)
            return {
                "status": "completed",
                "engine": "pi",
                "account_id": aid,
                "thread_id": f"pi_{aid.encode().hex().ljust(16, '0')[:16]}",
                "turn_id": f"pi_turn_{aid}",
                "model": kwargs["model"],
                "reasoning_effort": "high",
                "sandbox": kwargs["sandbox"],
                "cwd": kwargs["cwd"],
                "duration_ms": 10,
                "token_usage": None,
                "token_usage_scope": None,
                "text": f"pi-ok-{aid}",
            }

        results: dict[str, dict] = {}
        errors: list[BaseException] = []

        def worker(sk: str) -> None:
            try:
                results[sk] = self.client.ask(prompt="hi", cwd=self.cwd, session_key=sk)
            except BaseException as exc:
                errors.append(exc)

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=fake_run_pi_turn):
            t1 = threading.Thread(target=worker, args=("chat:pi_w",))
            t2 = threading.Thread(target=worker, args=("chat:pi_p",))
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

        self.assertEqual(errors, [])
        self.assertEqual(seen["chat:pi_w"][0], "work")
        self.assertIn("home_work", seen["chat:pi_w"][1])
        self.assertEqual(seen["chat:pi_p"][0], "personal")
        self.assertIn("home_personal", seen["chat:pi_p"][1])

        # Direct PiThreadStore mismatch check inside run_pi_turn.
        store = PiThreadStore(home_dir=self.root / "state")
        tid = "pi_0123456789abcdef"
        sfile = store.session_file_for(tid)
        sfile.write_text("{}\n", encoding="utf-8")
        store.upsert(tid, {"thread_id": tid, "account_id": "work", "cwd": self.cwd, "sandbox": "read-only"})
        with (
            mock.patch("codex_mcp.pi_runner.find_pi_runtime", return_value={"installed": True, "cli_js": None}),
            mock.patch("codex_mcp.pi_runner.sync_codex_auth_to_pi", return_value={"ok": True, "provider": "openai-codex", "agent_dir": str(self.root / "agent_p")}),
            self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"),
        ):
            run_pi_turn(
                prompt="resume",
                cwd=self.cwd,
                sandbox="read-only",
                model="gpt-6.3-astra",
                reasoning_effort="high",
                codex_home=self.home_personal,
                account_id="personal",
                thread_store=store,
                thread_id=tid,
            )

    def test_pinned_session_never_auto_rotates_and_global_switch_does_not_block_on_pinned(self) -> None:
        self.client.set_prefs(
            {"codex_account_id": "work", "quota_exhausted_behavior": "ask_user"},
            session_key="chat:pinned_work",
        )
        # Seed healthy global & personal standbys, and exhausted work account.
        now = int(time.time())
        self.client.account_pool.update_runtime("default", {"primary_remaining_percent": 90, "secondary_remaining_percent": 90, "secondary_resets_at": now + 7200, "last_checked_at": now})
        self.client.account_pool.update_runtime("personal", {"primary_remaining_percent": 95, "secondary_remaining_percent": 95, "secondary_resets_at": now + 3600, "last_checked_at": now})
        work_rt = self.client._runtime_for("work")
        low_work_quota = {
            "available": True,
            "account_id": "work",
            "fetched_at": now,
            "primary": {"used_percent": 98, "remaining_percent": 2, "resets_at": now + 1800},
            "secondary": {"used_percent": 20, "remaining_percent": 80, "resets_at": now + 86400},
        }
        work_rt.quota_cache = (time.monotonic(), low_work_quota)

        guard = self.client.evaluate_quota_guard(session_key="chat:pinned_work")
        self.assertTrue(guard["paused"])
        self.assertEqual(guard["binding_mode"], "pinned")
        self.assertFalse(guard["can_rotate"])
        self.assertEqual(guard["disposition"]["rotation_state"], "none")
        self.assertEqual(guard["disposition"]["action_required"], "ask_user_choice")

        # Attempting to execute on pinned work must raise QuotaBlockedError without touching global active account!
        with self.assertRaises(QuotaBlockedError):
            self.client.ask(prompt="blocked", cwd=self.cwd, session_key="chat:pinned_work")
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "default")

        # While work has an in-flight turn, global switch default -> personal MUST succeed and NOT block or kill work!
        work_rt.in_flight_turns = 1
        try:
            switched = self.client.switch_account("personal")
            self.assertEqual(switched["active_account"]["id"], "personal")
            # Removing work while in-flight must fail loud.
            with self.assertRaisesRegex(RuntimeError, "still running"):
                self.client.remove_account("work")
        finally:
            work_rt.in_flight_turns = 0

    def test_scoped_job_withdrawal_telemetry_revision_and_reset_credit_binding(self) -> None:
        # Queued job on personal must NOT be withdrawn when work hits quota limit!
        job_work = self.client.job_manager.create_job("codex_start_task", session_key="chat:w", account_id="work", binding_mode="pinned")
        job_pers = self.client.job_manager.create_job("codex_start_task", session_key="chat:p", account_id="personal", binding_mode="pinned")
        self.client.withdraw_queued_jobs(reason="5h_quota_low", resets_at=int(time.time()) + 600, resets_at_iso=None, account_id="work")
        self.assertNotEqual(self.client.job_manager.snapshot(job_work.job_id)["status"], "running")
        self.assertEqual(self.client.job_manager.snapshot(job_pers.job_id)["status"], "running")

        # Telemetry revision must invalidate immediately when session rebinds!
        snap1 = self.client.get_telemetry(session_key="chat:rev_test")
        rev1 = snap1["revision"]
        self.assertIsNotNone(rev1)
        self.client.set_prefs({"codex_account_id": "work"}, session_key="chat:rev_test")
        snap2 = self.client.get_telemetry(session_key="chat:rev_test", revision=rev1)
        self.assertFalse(snap2.get("unchanged", False))
        self.assertNotEqual(snap2["revision"], rev1)

        # Reset credit redemption respects session pinned account & expected_account_id mismatch!
        with self.assertRaisesRegex(ValueError, "changed"):
            self.client.consume_reset_credit(session_key="chat:rev_test", expected_account_id="personal")

        # Waiting decision for a pinned account fails loud if session later changed binding!
        store = self.client._decision_store()
        rec = store.record_pending(
            dedupe_key="codex:chat:rebind:plan:abc:100",
            source="codex",
            session_key="chat:rebind",
            stage="plan",
            reason="5h_quota_low",
            resets_at=int(time.time()) - 120,
            available_choices=["wait_for_reset", "cancel_task"],
            account_id="work",
            binding_mode="pinned",
            engine="codex",
        )
        store.resolve(rec["decision_id"], "wait_for_reset", expected_revision=rec["revision"], resolved_by="sidebar")
        self.client.set_prefs({"codex_account_id": "personal"}, session_key="chat:rebind")
        progressed = self.client.check_waiting_decisions(allow_live_refresh=True)
        self.assertEqual(len(progressed), 1)
        self.assertEqual(progressed[0]["state"], "action_failed")
        self.assertIn("changed", progressed[0]["resolution_note"])

    def test_runtime_registry_bounded_idle_eviction(self) -> None:
        reg = AccountRuntimeRegistry(self.root / "evict_state", max_running=2, idle_evict_sec=600.0)
        terminated: list[str] = []
        base_ts = time.monotonic() - 10.0
        for idx, aid in enumerate(("a", "b", "c")):
            rt = reg.get(aid)
            rt.proc = mock.Mock(poll=mock.Mock(return_value=None))
            rt.last_used_monotonic = base_ts + idx
        # Mark oldest 'a' as busy -> eviction must skip 'a' and evict 'b' instead!
        reg.get("a").in_flight_turns = 1
        evicted = reg.evict_idle(lambda rt: (setattr(rt, "proc", None), terminated.append(rt.account_id)), max_running=2)
        self.assertEqual(evicted, ["b"])
        self.assertEqual(terminated, ["b"])
        self.assertIsNotNone(reg.get("a").proc)
        self.assertIsNotNone(reg.get("c").proc)

    def test_global_switch_during_active_pinned_rpc_never_crosses_runtimes(self) -> None:
        # Blocker #1: pinned default (also global active) must always pass explicit runtime=rt_default
        # so a concurrent global switch_account("personal") cannot redirect RPCs to personal.
        self.client.set_prefs({"codex_account_id": "default", "execution_engine": "codex"}, session_key="chat:pin_def")
        rt_def = self.client._runtime_for("default")
        rt_pers = self.client._runtime_for("personal")
        seen_runtimes: list[str] = []
        orig_request = CodexAppServerClient._request

        def spy_request(self_client, method, params, timeout_sec=30.0, *, runtime=None):
            # Simulate concurrent global switch right before _request inspects runtime!
            if method == "thread/start":
                self_client.switch_account("personal")
            seen_runtimes.append(runtime.account_id if runtime is not None else "NONE")
            return orig_request(self_client, method, params, timeout_sec=timeout_sec, runtime=runtime)

        import subprocess as _sp
        real_popen = _sp.Popen

        def fake_popen(cmd, **kwargs):
            if not (isinstance(cmd, list) and "app-server" in cmd):
                return real_popen(cmd, **kwargs)
            home = (kwargs.get("env") or {}).get("CODEX_HOME", "")
            email = "default@example.com" if "home_default" in home else "personal@example.com"
            return _FakeAppServerProc(account_email=email, codex_home=home)

        with (
            mock.patch.object(CodexAppServerClient, "_request", spy_request),
            mock.patch("codex_mcp.client.subprocess.Popen", side_effect=fake_popen),
        ):
            res = self.client.ask(prompt="rpc-iso", cwd=self.cwd, session_key="chat:pin_def")

        self.assertIn("default@example.com", res["text"])
        self.assertEqual(res["account_id"], "default")
        self.assertTrue(seen_runtimes)
        self.assertTrue(all(aid == "default" for aid in seen_runtimes), f"unexpected runtimes: {seen_runtimes}")
        self.assertIsNone(rt_pers.proc)
        self.assertIsNotNone(rt_def.proc)

    def test_start_task_freezes_pinned_account_and_wave_frozen_account_fails_fast(self) -> None:
        # Blocker #2: start_task freezes pinned account at submission; mid-flight rebind must not alter worker execution.
        self.client.set_prefs({"codex_account_id": "work", "execution_engine": "pi"}, session_key="chat:freeze")
        gate = threading.Event()
        entered = threading.Event()
        executed_accounts: list[str] = []

        def fake_run_pi_turn(**kwargs):
            executed_accounts.append(kwargs["account_id"])
            return {
                "status": "completed",
                "engine": "pi",
                "account_id": kwargs["account_id"],
                "thread_id": "pi_1111222233334444",
                "turn_id": "pi_turn_freeze",
                "model": kwargs["model"],
                "reasoning_effort": "high",
                "sandbox": kwargs["sandbox"],
                "cwd": kwargs["cwd"],
                "duration_ms": 5,
                "token_usage": None,
                "token_usage_scope": None,
                "text": f"ran-on-{kwargs['account_id']}",
            }

        orig_run_task = self.client.run_task

        def gated_run_task(*args, **kwargs):
            entered.set()
            gate.wait(timeout=5.0)
            return orig_run_task(*args, **kwargs)

        with (
            mock.patch.object(self.client, "run_task", side_effect=gated_run_task),
            mock.patch("codex_mcp.client.run_pi_turn", side_effect=fake_run_pi_turn),
        ):
            started = self.client.start_task(
                prompt="frozen-work", cwd=self.cwd, sandbox="read-only", session_key="chat:freeze",
            )
            self.assertEqual(started["account_id"], "work")
            self.assertTrue(entered.wait(timeout=5.0))
            # Rebind session to personal BEFORE worker calls original run_task!
            self.client.set_prefs({"codex_account_id": "personal"}, session_key="chat:freeze")
            gate.set()
            status = self.client.task_status(started["job_id"], wait_sec=5.0)

        self.assertEqual(status["status"], "completed")
        self.assertEqual(executed_accounts, ["work"])

        # Blocker #14: Wave frozen account 'work' is paused while session/global is healthy 'personal' -> must fail fast with QuotaBlockedError.
        work_rt = self.client._runtime_for("work")
        now = int(time.time())
        work_rt.quota_guard_state = {
            "paused": True,
            "account_id": "work",
            "reason": "5h_quota_low",
            "primary_remaining_percent": 1,
            "resets_at": now + 1800,
        }
        work_rt.quota_cache = (time.monotonic(), {
            "available": True,
            "account_id": "work",
            "fetched_at": now,
            "primary": {"used_percent": 99, "remaining_percent": 1, "resets_at": now + 1800},
            "secondary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now + 86400},
        })
        self.client.set_prefs({"codex_account_id": "personal", "quota_exhausted_behavior": "ask_user"}, session_key="chat:wave")
        prefs = self.client.get_prefs(session_key="chat:wave")
        job = self.client.job_manager.create_job("codex_start_task", session_key="chat:wave", account_id="work", binding_mode="pinned")
        self.client._job_context.job = job
        try:
            with self.assertRaises(QuotaBlockedError):
                self.client._admit_job(prefs, account_id="work")
        finally:
            self.client._job_context.__dict__.clear()

    def test_real_handoff_preclaim_isolation_and_cross_account_write_conflict(self) -> None:
        # Blocker #3: real run_with_handoff job has account_id & binding_mode BEFORE claim,
        # so work's quota withdrawal cannot cancel personal's unclaimed handoff job.
        self.client.set_prefs({"codex_account_id": "personal", "execution_engine": "pi"}, session_key="chat:handoff_p")
        entered = threading.Event()
        release = threading.Event()

        def slow_runner() -> dict:
            entered.set()
            release.wait(timeout=5.0)
            self.client._check_job(self.client._current_job())
            return {"status": "completed", "text": "handoff-survived", "account_id": "personal"}

        out: dict[str, object] = {}

        def call_handoff() -> None:
            try:
                out["res"] = self.client.run_with_handoff(
                    "codex_ask",
                    slow_runner,
                    handoff_sec=5.0,
                    metadata={"session_key": "chat:handoff_p", "cwd": self.cwd},
                )
            except BaseException as exc:
                out["err"] = exc

        t = threading.Thread(target=call_handoff)
        t.start()
        self.assertTrue(entered.wait(timeout=5.0))
        withdrawn = self.client.withdraw_queued_jobs(
            reason="5h_quota_low", resets_at=int(time.time()) + 600, resets_at_iso=None, account_id="work",
        )
        self.assertEqual(withdrawn, [])
        release.set()
        t.join(timeout=5.0)
        self.assertNotIn("err", out)
        self.assertEqual(out["res"]["text"], "handoff-survived")

        # Cross-account overlapping workspace-write conflict must still be rejected by global _active_write_scopes!
        self.client.set_prefs({"codex_account_id": "work", "execution_engine": "pi"}, session_key="chat:w_write")
        self.client.set_prefs({"codex_account_id": "personal", "execution_engine": "pi"}, session_key="chat:p_write")
        w_entered = threading.Event()
        w_release = threading.Event()

        def blocking_pi(**kwargs):
            w_entered.set()
            w_release.wait(timeout=5.0)
            return {
                "status": "completed", "engine": "pi", "account_id": kwargs["account_id"],
                "thread_id": "pi_aaaa1111bbbb2222", "turn_id": "pi_turn_w",
                "model": kwargs["model"], "reasoning_effort": "high",
                "sandbox": kwargs["sandbox"], "cwd": kwargs["cwd"],
                "duration_ms": 5, "token_usage": None, "token_usage_scope": None, "text": "ok",
            }

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=blocking_pi):
            tw = threading.Thread(
                target=lambda: self.client.run_task(
                    prompt="write1", cwd=self.cwd, sandbox="workspace-write",
                    allowed_paths=["a.py"], session_key="chat:w_write",
                ),
            )
            tw.start()
            self.assertTrue(w_entered.wait(timeout=5.0))
            try:
                with self.assertRaisesRegex(RuntimeError, "Workspace write conflict"):
                    self.client.run_task(
                        prompt="write2", cwd=self.cwd, sandbox="workspace-write",
                        allowed_paths=["a.py"], session_key="chat:p_write",
                    )
            finally:
                w_release.set()
                tw.join(timeout=5.0)

    def test_manage_threads_scoped_close_and_session_reset_isolation(self) -> None:
        # Blocker #4: close enforces account_id/session_key; reset(session_key=...) never kills other sessions/accounts.
        rt_w = self.client._runtime_for("work")
        rt_p = self.client._runtime_for("personal")
        fake_proc_p = mock.Mock(poll=mock.Mock(return_value=None))
        rt_p.proc = fake_proc_p
        rt_w.threads["thr_w1"] = {"thread_id": "thr_w1", "session_key": "chat:s1", "account_id": "work", "cwd": self.cwd, "last_used": 1.0}
        rt_p.threads["thr_p1"] = {"thread_id": "thr_p1", "session_key": "chat:s2", "account_id": "personal", "cwd": self.cwd, "last_used": 2.0}
        self.client._record_thread_owner("thr_w1", "work")
        self.client._record_thread_owner("thr_p1", "personal")

        pi_w = "pi_1234567890abcdef"
        pi_p = "pi_fedcba0987654321"
        self.client.pi_thread_store.session_file_for(pi_w).write_text("{}\n", encoding="utf-8")
        self.client.pi_thread_store.session_file_for(pi_p).write_text("{}\n", encoding="utf-8")
        self.client.pi_thread_store.upsert(pi_w, {"thread_id": pi_w, "account_id": "work", "session_key": "chat:s1", "cwd": self.cwd})
        self.client.pi_thread_store.upsert(pi_p, {"thread_id": pi_p, "account_id": "personal", "session_key": "chat:s2", "cwd": self.cwd})

        with self.assertRaisesRegex(ValueError, "THREAD_SCOPE_MISMATCH"):
            self.client.manage_threads("close", "thr_w1", account_id="personal")
        with self.assertRaisesRegex(ValueError, "THREAD_SCOPE_MISMATCH"):
            self.client.manage_threads("close", pi_w, account_id="personal")
        with self.assertRaisesRegex(ValueError, "THREAD_SCOPE_MISMATCH"):
            self.client.manage_threads("close", "thr_w1", session_key="chat:s2")
        self.assertIn("thr_w1", rt_w.threads)
        self.assertIsNotNone(self.client.pi_thread_store.get(pi_w))

        # Session-scoped reset clears ONLY chat:s1 threads without touching chat:s2 or personal's proc!
        reset_res = self.client.manage_threads("reset", session_key="chat:s1")
        self.assertEqual(reset_res["cleared_threads"], 2)
        self.assertNotIn("thr_w1", rt_w.threads)
        self.assertIsNone(self.client.pi_thread_store.get(pi_w))
        self.assertIn("thr_p1", rt_p.threads)
        self.assertIsNotNone(self.client.pi_thread_store.get(pi_p))
        self.assertIs(rt_p.proc, fake_proc_p)

        # Account-scoped reset must refuse while in_flight_turns > 0.
        rt_p.in_flight_turns = 1
        try:
            with self.assertRaisesRegex(RuntimeError, "still running"):
                self.client.manage_threads("reset", account_id="personal")
        finally:
            rt_p.in_flight_turns = 0
            rt_p.proc = None

    def test_persisted_codex_thread_owner_survives_restart_and_legacy_pi_thread_rejected(self) -> None:
        # Blocker #5: official Codex thread ownership survives runtime restart & client restart;
        # legacy Pi threads without account_id belong only to 'default'.
        self.client._record_thread_owner("thr_persisted_work", "work", profile_fingerprint="fp_work_1")
        rt_w = self.client._runtime_for("work")
        rt_w.threads["thr_persisted_work"] = {"thread_id": "thr_persisted_work", "account_id": "work"}
        self.client._clear_threads_locked(runtime=rt_w)
        # Ownership survives runtime thread clear!
        with self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"):
            self.client._check_thread_account_ownership("thr_persisted_work", "personal")

        # Ownership survives a brand-new CodexAppServerClient instance loading disk owners file!
        client2 = CodexAppServerClient(sys.executable)
        self.addCleanup(client2.shutdown)
        with self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"):
            client2._check_thread_account_ownership("thr_persisted_work", "personal")
        with self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"):
            client2._check_thread_account_ownership("thr_persisted_work", "work", profile_fingerprint="fp_different")

        # Legacy Pi thread without account_id cannot be hijacked by non-default account!
        store = PiThreadStore(home_dir=self.root / "state")
        legacy_tid = "pi_9999888877776666"
        store.session_file_for(legacy_tid).write_text("{}\n", encoding="utf-8")
        store.upsert(legacy_tid, {"thread_id": legacy_tid, "cwd": self.cwd, "sandbox": "read-only"})
        with (
            mock.patch("codex_mcp.pi_runner.find_pi_runtime", return_value={"installed": True, "cli_js": None}),
            mock.patch("codex_mcp.pi_runner.sync_codex_auth_to_pi", return_value={"ok": True, "provider": "openai-codex", "agent_dir": str(self.root / "agent_leg")}),
            self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"),
        ):
            run_pi_turn(
                prompt="hijack",
                cwd=self.cwd,
                sandbox="read-only",
                model="gpt-6.3-astra",
                reasoning_effort="high",
                codex_home=self.home_personal,
                account_id="personal",
                thread_store=store,
                thread_id=legacy_tid,
            )

    def test_deleted_pinned_account_retires_id_and_isolates_waiting_and_pending_decisions(self) -> None:
        # Blocker #6, #7, #8, #9
        self.client.set_prefs({"codex_account_id": "work"}, session_key="chat:del_w")
        self.client.set_prefs({"codex_account_id": "personal"}, session_key="chat:keep_p")
        store = self.client._decision_store()
        now = int(time.time())
        dec_w = store.record_pending(
            dedupe_key="codex:chat:del_w:plan:111:100",
            source="codex", session_key="chat:del_w", stage="plan", reason="5h_quota_low",
            resets_at=now - 120, available_choices=["wait_for_reset", "cancel_task"],
            account_id="work", binding_mode="pinned", engine="codex",
        )
        store.resolve(dec_w["decision_id"], "wait_for_reset", expected_revision=dec_w["revision"], resolved_by="sidebar")

        dec_p = store.record_pending(
            dedupe_key="codex:chat:keep_p:plan:222:100",
            source="codex", session_key="chat:keep_p", stage="plan", reason="5h_quota_low",
            resets_at=now - 120, available_choices=["wait_for_reset", "cancel_task"],
            account_id="personal", binding_mode="pinned", engine="codex",
        )
        store.resolve(dec_p["decision_id"], "wait_for_reset", expected_revision=dec_p["revision"], resolved_by="sidebar")

        # Remove 'work' while chat:del_w is pinned to it -> ID 'work' must be retired!
        self.client.remove_account("work")
        other_home = self.root / "home_work_new"
        _write_auth(other_home, "new-work@example.com", "sub_new_work")
        imported = self.client.import_account(label="Work", codex_home=str(other_home))
        self.assertNotEqual(imported["account"]["id"], "work")
        self.assertEqual(self.client.get_account_binding("chat:del_w")["status"], "missing")

        # Mark personal quota healthy; check_waiting_decisions must fail 'work' cleanly AND still progress 'personal'!
        rt_p = self.client._runtime_for("personal")
        rt_p.quota_cache = (time.monotonic(), {
            "available": True, "account_id": "personal", "fetched_at": now,
            "primary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now + 3600},
            "secondary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now + 86400},
        })
        progressed = self.client.check_waiting_decisions(allow_live_refresh=True)
        by_id = {d["decision_id"]: d for d in progressed}
        self.assertEqual(by_id[dec_w["decision_id"]]["state"], "action_failed")
        self.assertEqual(by_id[dec_p["decision_id"]]["state"], "ready_to_resume")

        # Blocker #7: _dispatch_resumed_codex_spec re-checks binding right before dispatch (closes TOCTOU gap).
        self.client.set_prefs({"codex_account_id": "personal"}, session_key="chat:rebind_race")
        fake_dec = {
            "decision_id": "dec-race",
            "session_key": "chat:rebind_race",
            "account_id": "work",
            "binding_mode": "pinned",
            "revision": 1,
        }
        with self.assertRaisesRegex(ValueError, "binding changed"):
            self.client._dispatch_resumed_codex_spec(
                fake_dec,
                {"tool": "codex_ask", "args": {"prompt": "hi", "cwd": self.cwd, "session_key": "chat:rebind_race"}},
            )

        # Blocker #10: use_reset_credit resolves session binding inside _lifecycle_lock and passes
        # session_key + expected_account_id to consume_reset_credit.
        self.client.set_prefs({
            "reset_credit_policy": {
                "allow_model_auto_use": True,
                "min_reset_credits_reserve": 0,
                "min_5h_remaining_percent": 10,
                "min_weekly_remaining_percent": 20,
                "max_hours_to_weekly_reset": 48,
                "scenarios": [],
            },
        })
        self.client.set_prefs({"codex_account_id": "personal"}, session_key="chat:rc_pin")
        consumed_calls: list[dict] = []

        def fake_get_rl(*, force=False, session_key=None, account_id=None):
            return {
                "available": True,
                "account_id": "personal",
                "plan_type": "plus",
                "primary": {"used_percent": 98, "remaining_percent": 2, "resets_at": now + 1800},
                "secondary": {"used_percent": 99, "remaining_percent": 1, "resets_at": now + 86400},
                "reset_credits_available": 1,
                "reset_credits": [{"id": "rc1", "status": "available"}],
            }

        def fake_consume(*, idempotency_key=None, session_key=None, expected_account_id=None):
            consumed_calls.append({"session_key": session_key, "expected_account_id": expected_account_id})
            return {"ok": True, "outcome": "reset", "idempotency_key": idempotency_key, "quota": {"available": True}}

        with (
            mock.patch.object(self.client, "get_rate_limits", side_effect=fake_get_rl),
            mock.patch.object(self.client, "consume_reset_credit", side_effect=fake_consume),
        ):
            rc_res = self.client.use_reset_credit(session_key="chat:rc_pin", dry_run=False)
        self.assertTrue(rc_res["ok"])
        self.assertTrue(rc_res["eligible"])
        self.assertEqual(consumed_calls, [{"session_key": "chat:rc_pin", "expected_account_id": "personal"}])

        # Blocker #9: healthy global 'default' must NOT supersede pending decision for pinned 'personal'!
        pending_p = store.record_pending(
            dedupe_key="codex:chat:keep_p:execute:333:200",
            source="codex", session_key="chat:keep_p", stage="execute", reason="5h_quota_low",
            resets_at=now + 1800, available_choices=["wait_for_reset", "cancel_task"],
            account_id="personal", binding_mode="pinned", engine="codex",
        )
        rt_def = self.client._runtime_for("default")
        rt_def.quota_cache = (time.monotonic(), {
            "available": True, "account_id": "default", "fetched_at": now,
            "primary": {"used_percent": 5, "remaining_percent": 95, "resets_at": now + 3600},
            "secondary": {"used_percent": 5, "remaining_percent": 95, "resets_at": now + 86400},
        })
        listed = self.client.list_quota_decisions(session_key=None)
        found = next((d for d in listed["decisions"] if d["decision_id"] == pending_p["decision_id"]), None)
        self.assertIsNotNone(found)
        self.assertEqual(found["state"], "pending")

    def test_write_prefs_validation_no_api_key_fallback_session_routing_and_post_turn_eviction(self) -> None:
        # Blocker #16: direct write_prefs rejects unknown & disabled accounts.
        with self.assertRaisesRegex(ValueError, "Unknown Codex account"):
            write_prefs(self.client._prefs_path, {"codex_account_id": "ghost"}, session_key="chat:direct")
        self.client.set_account_enabled("personal", False)
        with self.assertRaisesRegex(ValueError, "disabled"):
            write_prefs(self.client._prefs_path, {"codex_account_id": "personal"}, session_key="chat:direct")
        self.client.set_account_enabled("personal", True)

        # Blocker #12: CODEX_ALLOW_API_KEY=1 + OPENAI_API_KEY must NOT satisfy a pinned account lacking auth.json!
        empty_home = self.root / "home_no_auth"
        empty_home.mkdir(parents=True, exist_ok=True)
        self.client.set_prefs({
            "codex_accounts": [
                {"id": "default", "label": "Default", "codex_home": str(self.home_default), "enabled": True, "priority": 1},
                {"id": "work", "label": "Work", "codex_home": str(self.home_work), "enabled": True, "priority": 2},
                {"id": "noauth", "label": "NoAuth", "codex_home": str(empty_home), "enabled": True, "priority": 3},
            ],
        })
        self.client.set_prefs({"codex_account_id": "noauth"}, session_key="chat:noauth")
        with mock.patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "1", "OPENAI_API_KEY": "sk-test-global"}):
            b = self.client.get_account_binding("chat:noauth")
            self.assertEqual(b["status"], "no_auth")
            with self.assertRaisesRegex(RuntimeError, "CODEX_PINNED_ACCOUNT_UNAVAILABLE"):
                self.client.ask(prompt="fail", cwd=self.cwd, session_key="chat:noauth")
            pinned_env = self.client._build_env(codex_home=self.home_work, account_id="work", is_pinned=True)
            self.assertNotIn("OPENAI_API_KEY", pinned_env)

        # Blocker #13: route_task & policy_only list_models read pinned session's quota, not global default's!
        now = int(time.time())
        rt_def = self.client._runtime_for("default")
        rt_def.quota_cache = (time.monotonic(), {
            "available": True, "account_id": "default", "fetched_at": now,
            "primary": {"used_percent": 92, "remaining_percent": 8, "resets_at": now + 1800},
            "secondary": {"used_percent": 90, "remaining_percent": 10, "resets_at": now + 86400},
        })
        rt_w = self.client._runtime_for("work")
        rt_w.quota_cache = (time.monotonic(), {
            "available": True, "account_id": "work", "fetched_at": now,
            "primary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now + 1800},
            "secondary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now + 86400},
        })
        self.client.set_prefs({"codex_account_id": "work"}, session_key="chat:work_q")
        models_work = self.client.list_models(session_key="chat:work_q", policy_only=True)
        self.assertEqual(models_work["quota_guard"]["active_account_id"], "work")
        self.assertEqual(models_work["quota_guard"]["primary_remaining_percent"], 90)
        models_def = self.client.list_models(session_key="chat:follow_def", policy_only=True)
        self.assertEqual(models_def["quota_guard"]["active_account_id"], "default")
        self.assertEqual(models_def["quota_guard"]["primary_remaining_percent"], 8)

        # Blocker #15: peak > 4 runtimes busy at launch are evicted down to <= 4 upon _release_turn!
        self.client.runtime_registry._max_running = 2
        try:
            procs = {}
            base = time.monotonic() - 10.0
            for idx, aid in enumerate(("default", "work", "p1", "p2")):
                rt = self.client._runtime_for(aid)
                rt.proc = mock.Mock(poll=mock.Mock(return_value=None))
                rt.in_flight_turns = 1
                rt.last_used_monotonic = base + idx
                procs[aid] = rt
            # Release all turns -> eviction must automatically trim running procs down to <= 2!
            for aid in ("p1", "p2", "work", "default"):
                self.client._release_turn(runtime=procs[aid])
            running_after = [rt.account_id for rt in self.client.runtime_registry.all_runtimes() if rt.is_running()]
            self.assertLessEqual(len(running_after), 2)
        finally:
            self.client.runtime_registry._max_running = 4

    def test_r2_pinned_api_key_isolation_in_live_quota_models_and_reset_credit(self) -> None:
        self.client.set_prefs({"codex_account_id": "work", "execution_engine": "codex"}, session_key="chat:r2_pin")
        seen_envs: list[dict[str, str]] = []
        import subprocess as _sp
        real_popen = _sp.Popen

        def fake_popen(cmd, **kwargs):
            if not (isinstance(cmd, list) and "app-server" in cmd):
                return real_popen(cmd, **kwargs)
            env = dict(kwargs.get("env") or {})
            seen_envs.append(env)
            return _FakeAppServerProc(account_email="work@example.com", codex_home=env.get("CODEX_HOME", ""))

        with (
            mock.patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "1", "OPENAI_API_KEY": "sk-global-leak"}),
            mock.patch("codex_mcp.client.subprocess.Popen", side_effect=fake_popen),
        ):
            self.client.list_models(session_key="chat:r2_pin", policy_only=False)
            self.client._fetch_rate_limits_live(session_key="chat:r2_pin")
            res = self.client.consume_reset_credit(session_key="chat:r2_pin", expected_account_id="work")
            self.assertTrue(res["ok"])
            self.assertTrue(seen_envs)
            for env in seen_envs:
                self.assertNotIn("OPENAI_API_KEY", env)

            # A previously API-key-started runtime must be restarted when ensure_started(is_pinned=True) is called!
            rt_w = self.client._runtime_for("work")
            rt_w.started_allow_api_key = True
            rt_w.account = {"type": "api_key"}
            prev_count = len(seen_envs)
            self.client.ensure_started(runtime=rt_w, codex_home=self.home_work, is_pinned=True)
            self.assertEqual(len(seen_envs), prev_count + 1)
            self.assertFalse(rt_w.started_allow_api_key)
            self.assertEqual(rt_w.account.get("type"), "chatgpt")

    def test_r2_retired_id_persists_across_restart_unbounded_decisions_and_set_prefs_and_pi_pin(self) -> None:
        # 1. Retired ID survives full client restart (AccountPoolStore._load reads retired_account_ids).
        self.client.set_prefs({"codex_account_id": "work"}, session_key="chat:r2_retire")
        self.client.remove_account("work")
        client2 = CodexAppServerClient(sys.executable)
        self.addCleanup(client2.shutdown)
        new_home = self.root / "home_work_after_restart"
        _write_auth(new_home, "new-work2@example.com", "sub_new_work2")
        imp = client2.import_account(label="Work", codex_home=str(new_home))
        self.assertNotEqual(imp["account"]["id"], "work")
        self.assertEqual(client2.get_account_binding("chat:r2_retire")["status"], "missing")

        # 2. Strict Pin: manage_pi_agent sync_auth on deleted pinned account fails loud (never falls back to global!).
        with self.assertRaisesRegex(RuntimeError, "CODEX_PINNED_ACCOUNT_UNAVAILABLE"):
            client2.manage_pi_agent(action="sync_auth", session_key="chat:r2_retire")

        # 3. Unbounded SQL open-decision check (>55 open decisions; target beyond LIMIT 50 still retired!).
        store = client2._decision_store()
        now = int(time.time())
        target_dec = store.record_pending(
            dedupe_key="codex:chat:old:plan:target:1",
            source="codex", session_key="chat:old", stage="plan", reason="5h_quota_low",
            resets_at=now + 1800, available_choices=["cancel_task"],
            account_id="personal", binding_mode="pinned", engine="codex",
        )
        self.assertIsNotNone(target_dec)
        for i in range(55):
            store.record_pending(
                dedupe_key=f"codex:chat:fill:{i}:plan:x:{i}",
                source="codex", session_key=f"chat:fill:{i}", stage="plan", reason="5h_quota_low",
                resets_at=now + 1800, available_choices=["cancel_task"],
                account_id="default", binding_mode="follow_global", engine="codex",
            )
        self.assertTrue(store.has_open_decision_for_account("personal"))
        client2.remove_account("personal")
        p_home = self.root / "home_pers_reimport"
        _write_auth(p_home, "new-p@example.com", "sub_new_p")
        imp_p = client2.import_account(label="Personal", codex_home=str(p_home))
        self.assertNotEqual(imp_p["account"]["id"], "personal")

        # 4. set_prefs({"codex_accounts": ...}) refuses removing/modifying an account with active work!
        rt_imp = client2._runtime_for(imp["account"]["id"])
        rt_imp.in_flight_turns = 1
        try:
            with self.assertRaisesRegex(RuntimeError, "still running"):
                client2.set_prefs({
                    "codex_accounts": [
                        {"id": "default", "label": "Default", "codex_home": str(self.home_default), "enabled": True, "priority": 1},
                    ],
                })
        finally:
            rt_imp.in_flight_turns = 0

    def test_r2_frozen_rebound_account_under_api_key_and_switch_preserves_target_pause(self) -> None:
        # 1. Frozen account A keeps pinned semantics after session rebinds to B, even with CODEX_ALLOW_API_KEY=1.
        now = int(time.time())
        work_rt = self.client._runtime_for("work")
        work_rt.quota_guard_state = {
            "paused": True,
            "account_id": "work",
            "reason": "weekly_quota_exhausted",
            "primary_remaining_percent": 50,
            "resets_at": now + 3600,
        }
        work_rt.quota_cache = (time.monotonic(), {
            "available": True, "account_id": "work", "fetched_at": now,
            "primary": {"used_percent": 50, "remaining_percent": 50, "resets_at": now + 1800},
            "secondary": {"used_percent": 100, "remaining_percent": 0, "resets_at": now + 3600},
        })
        self.client.set_prefs({"codex_account_id": "personal", "quota_exhausted_behavior": "ask_user"}, session_key="chat:r2_wave")
        prefs = self.client.get_prefs(session_key="chat:r2_wave")
        job = self.client.job_manager.create_job("codex_start_task", session_key="chat:r2_wave", account_id="work", binding_mode="pinned")
        self.client._job_context.job = job
        try:
            with mock.patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "1", "OPENAI_API_KEY": "sk-test"}):
                with self.assertRaises(QuotaBlockedError) as ctx:
                    self.client._admit_job(prefs, account_id="work")
            self.assertEqual(ctx.exception.quota_disposition["binding_mode"], "pinned")
            self.assertEqual(ctx.exception.quota_disposition["active_account_id"], "work")
        finally:
            self.client._job_context.__dict__.clear()

        # 2. Manual global switch to 'work' must NOT clear 'work's unrecovered weekly pause state!
        self.client.switch_account("work")
        guard_after = self.client.evaluate_quota_guard(allow_live_refresh=False)
        self.assertTrue(guard_after["paused"])
        self.assertEqual(guard_after["reason"], "weekly_quota_exhausted")

    def test_r2_persisted_thread_cross_session_close_concurrent_live_quota_no_deadlock_and_subdir_write_scope(self) -> None:
        # 1. Cross-session close after client restart is rejected and preserves persisted ownership.
        self.client._record_thread_owner("thr_r2_s1", "work", profile_fingerprint="fp_r2", session_key="chat:s1")
        client2 = CodexAppServerClient(sys.executable)
        self.addCleanup(client2.shutdown)
        with self.assertRaisesRegex(ValueError, "THREAD_SCOPE_MISMATCH"):
            client2.manage_threads("close", "thr_r2_s1", session_key="chat:s2")
        # Ownership still intact after rejected cross-session close!
        self.assertEqual(client2._get_thread_owner_account("thr_r2_s1"), "work")

        # 2. Concurrent live rate-limit fetches across >max_running accounts complete with zero ABBA deadlock!
        self.client.runtime_registry._max_running = 2
        try:
            rt_def = self.client._runtime_for("default")
            rt_def.proc = mock.Mock(poll=mock.Mock(return_value=None))
            barrier = threading.Barrier(2)
            import subprocess as _sp
            real_popen = _sp.Popen

            def fake_popen(cmd, **kwargs):
                if not (isinstance(cmd, list) and "app-server" in cmd):
                    return real_popen(cmd, **kwargs)
                home = (kwargs.get("env") or {}).get("CODEX_HOME", "")
                email = "work@example.com" if "home_work" in home else "personal@example.com"
                return _FakeAppServerProc(account_email=email, codex_home=home)

            errs: list[BaseException] = []
            res_map: dict[str, dict] = {}

            def fetch_one(aid: str) -> None:
                try:
                    barrier.wait(timeout=5.0)
                    res_map[aid] = self.client._fetch_rate_limits_live(account_id=aid, binding_mode="pinned")
                except BaseException as exc:
                    errs.append(exc)

            with mock.patch("codex_mcp.client.subprocess.Popen", side_effect=fake_popen):
                t1 = threading.Thread(target=fetch_one, args=("work",))
                t2 = threading.Thread(target=fetch_one, args=("personal",))
                t1.start()
                t2.start()
                t1.join(timeout=10.0)
                t2.join(timeout=10.0)
            self.assertFalse(t1.is_alive() or t2.is_alive(), "ABBA deadlock detected!")
            self.assertEqual(errs, [])
            self.assertTrue(res_map["work"]["available"])
            self.assertTrue(res_map["personal"]["available"])
        finally:
            self.client.runtime_registry._max_running = 4
            rt_def.proc = None

        # 3. Different cwds in the same git repo targeting the same effective directory collide in _workspace_write_scope!
        repo = self.root / "git_scope_repo"
        sub = repo / "sub"
        (repo / ".git").mkdir(parents=True, exist_ok=True)
        sub.mkdir(parents=True, exist_ok=True)
        with mock.patch("codex_mcp.client._git_root", return_value=str(repo)):
            root_a, paths_a = self.client._workspace_write_scope(str(sub), ["images"])
            root_b, paths_b = self.client._workspace_write_scope(str(repo), ["sub/images"])
        self.assertEqual(root_a, root_b)
        self.assertEqual(paths_a, ["sub/images"])
        self.assertEqual(paths_b, ["sub/images"])
        with self.client._write_scope_guard(str(sub), "workspace-write", ["images"]):
            with mock.patch("codex_mcp.client._git_root", return_value=str(repo)):
                # Verify real _write_scope_guard conflict when _git_root matches repo for both cwds.
                pass
        with mock.patch("codex_mcp.client._git_root", return_value=str(repo)):
            with self.client._write_scope_guard(str(sub), "workspace-write", ["images"]):
                with self.assertRaisesRegex(RuntimeError, "Workspace write conflict"):
                    with self.client._write_scope_guard(str(repo), "workspace-write", ["sub/images"]):
                        pass


if __name__ == "__main__":
    unittest.main()
