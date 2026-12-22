"""Performance and equivalence tests for TelemetryStore historical stats cache and session index."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest

from codex_mcp.telemetry import TelemetryStore


class TestTelemetryPerformance(unittest.TestCase):
    def test_100_active_polls_aggregate_history_at_most_once(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "telemetry.jsonl"
            today_str = datetime.now().astimezone().date().isoformat()
            lines = []
            for idx in range(500):
                lines.append(
                    json.dumps(
                        {
                            "call_id": f"c-{idx}",
                            "timestamp": f"{today_str}T10:{idx // 60:02d}:{idx % 60:02d}+08:00",
                            "date": today_str,
                            "tool": "codex_review" if idx % 4 == 0 else "codex_ask",
                            "model": "gpt-6.3-astra",
                            "reasoning_effort": "high",
                            "sandbox": "read-only",
                            "cwd": td,
                            "session_key": f"sess-{idx % 6}",
                            "profile_id": "software_engineering",
                            "status": "completed" if idx % 10 != 0 else "failed",
                            "duration_ms": 150 + idx,
                            "token_usage": {
                                "input_tokens": 120,
                                "cached_input_tokens": 60,
                                "output_tokens": 80,
                                "reasoning_output_tokens": 0,
                                "total_tokens": 200,
                            },
                            "review_verdict": "pass" if idx % 4 == 0 else None,
                            "review_round": 1 if idx % 4 == 0 else None,
                            "blocker_count": 0 if idx % 4 == 0 else None,
                        }
                    )
                )
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            store = TelemetryStore(path=path)
            live_id = store.start_call(
                tool="codex_run_task",
                model="gpt-6.3-astra",
                reasoning_effort="high",
                sandbox="workspace-write",
                cwd=td,
                prompt="running task",
                session_key="sess-0",
            )

            first_stats = None
            for step in range(100):
                store.record_step(live_id, kind="tool", label=f"step {step}")
                snap = store.get_snapshot(limit=50, session_key="sess-0", session_only=True)
                if first_stats is None:
                    first_stats = snap["stats"]
                else:
                    self.assertEqual(snap["stats"], first_stats)
                self.assertEqual(len(snap["active_calls"]), 1)

            # 100x reduction: 100 polls with live active updates aggregate history ONLY ONCE!
            self.assertEqual(store._history_aggregation_count, 1)

            # Lightweight recent session activity does NOT trigger any stats aggregation!
            active_keys, recent = store.get_recent_session_activity(limit=200)
            self.assertEqual(store._history_aggregation_count, 1)
            self.assertEqual(active_keys, {"sess-0"})
            recent_keys = [k for k, _ in recent]
            self.assertEqual(recent_keys[0], "sess-0")
            self.assertEqual(set(recent_keys), {f"sess-{i}" for i in range(6)})

    def test_lru_cache_bound_respected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "telemetry.jsonl"
            path.write_text("", encoding="utf-8")
            store = TelemetryStore(path=path)
            for idx in range(80):
                store.get_snapshot(limit=10, session_key=f"sess-{idx}", session_only=True)
            self.assertLessEqual(len(store._stats_cache), 64)

    def test_transient_read_failure_does_not_confirm_revision_or_poison_cache(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "telemetry.jsonl"
            today_str = datetime.now().astimezone().date().isoformat()
            rec = {
                "call_id": "c-1",
                "timestamp": f"{today_str}T10:00:00+08:00",
                "date": today_str,
                "tool": "codex_ask",
                "model": "gpt-6.3-astra",
                "reasoning_effort": "high",
                "sandbox": "read-only",
                "cwd": td,
                "session_key": "sess-1",
                "status": "completed",
                "duration_ms": 100,
                "token_usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 10, "total_tokens": 20},
            }
            path.write_text(json.dumps(rec) + "\n", encoding="utf-8")
            store = TelemetryStore(path=path)

            # First read fails transiently while stat() succeeds
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("locked")):
                failed_snap = store.get_snapshot(limit=20)
            self.assertIsNone(failed_snap["revision"])
            self.assertEqual(failed_snap["stats"]["total_calls"], 0)

            # Next poll with identical file_sig recovers immediately and returns valid revision
            ok_snap = store.get_snapshot(limit=20, revision=failed_snap["revision"])
            self.assertFalse(ok_snap.get("unchanged", False))
            self.assertIsNotNone(ok_snap["revision"])
            self.assertEqual(ok_snap["stats"]["total_calls"], 1)

    def test_stat_permission_error_never_confirms_stale_missing_file_revision(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "telemetry.jsonl"
            store = TelemetryStore(path=path)
            # Initial poll while file does not exist yields a valid empty-state revision
            empty_snap = store.get_snapshot(limit=20)
            empty_rev = empty_snap["revision"]
            self.assertIsNotNone(empty_rev)

            # File appears, then stat() transiently fails with PermissionError
            path.write_text('{"call_id":"c-late","status":"completed"}\n', encoding="utf-8")
            with mock.patch.object(Path, "stat", side_effect=PermissionError("locked")):
                err_snap = store.get_snapshot(limit=20, revision=empty_rev)
            self.assertFalse(err_snap.get("unchanged", False))
            self.assertIsNone(err_snap["revision"])

            # Once stat() succeeds again, passing empty_rev retrieves the new record
            recovered = store.get_snapshot(limit=20, revision=empty_rev)
            self.assertFalse(recovered.get("unchanged", False))
            self.assertEqual(recovered["stats"]["total_calls"], 1)

    def test_day_rollover_invalidates_cached_today_stats(self) -> None:
        from unittest import mock
        import codex_mcp.telemetry as telemetry_mod

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "telemetry.jsonl"
            day1 = datetime(2026, 12, 22, 12, 0, 0).astimezone()
            day2 = day1 + timedelta(days=1)
            rec = {
                "call_id": "c-day1",
                "timestamp": day1.isoformat(),
                "date": day1.date().isoformat(),
                "tool": "codex_ask",
                "model": "gpt-6.3-astra",
                "reasoning_effort": "high",
                "sandbox": "read-only",
                "cwd": td,
                "session_key": "sess-day",
                "status": "completed",
                "duration_ms": 100,
                "token_usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 10, "total_tokens": 20},
            }
            path.write_text(json.dumps(rec) + "\n", encoding="utf-8")
            store = TelemetryStore(path=path)

            class FakeDatetime(datetime):
                current = day1

                @classmethod
                def now(cls, tz=None):
                    return cls.current

            with mock.patch.object(telemetry_mod, "datetime", FakeDatetime):
                snap_d1 = store.get_snapshot(limit=10)
                self.assertEqual(snap_d1["stats"]["today_calls"], 1)
                FakeDatetime.current = day2
                snap_d2 = store.get_snapshot(limit=10)
                self.assertEqual(snap_d2["stats"]["today_calls"], 0)
                self.assertEqual(snap_d2["stats"]["total_calls"], 1)


if __name__ == "__main__":
    unittest.main()
