"""Tests for unified cross-process file locking and atomic file persistence."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from codex_mcp.fs_utils import (
    atomic_replace,
    atomic_write_json,
    atomic_write_text,
    derive_temp_lock_path,
    interprocess_lock,
)


class TestFsUtils(unittest.TestCase):
    def test_derive_temp_lock_path_stable_and_prefixed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "prefs.json"
            l1 = derive_temp_lock_path(p, prefix="codex-mcp-prefs")
            l2 = derive_temp_lock_path(p, prefix="codex-mcp-prefs")
            self.assertEqual(l1, l2)
            self.assertTrue(l1.name.startswith("codex-mcp-prefs-"))
            self.assertTrue(l1.name.endswith(".lock"))

    def test_atomic_write_json_roundtrip_and_cleanup_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "state.json"
            atomic_write_json(target, {"hello": "世界", "n": 42}, fsync=True)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"hello": "世界", "n": 42})

            with self.assertRaises(ValueError):
                atomic_write_json(target, {"bad": float("nan")}, allow_nan=False)
            # Original file intact and no stray temp files left behind
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"hello": "世界", "n": 42})
            self.assertEqual([p.name for p in Path(td).iterdir()], ["state.json"])

    def test_atomic_replace_retries_transient_windows_permission_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.tmp"
            dst = Path(td) / "dst.json"
            src.write_text("ok", encoding="utf-8")

            calls = {"count": 0}
            real_replace = os.replace

            def flaky_replace(a, b):
                calls["count"] += 1
                if calls["count"] < 3:
                    raise PermissionError("transient lock")
                return real_replace(a, b)

            with mock.patch.object(os, "name", "nt"), mock.patch("os.replace", side_effect=flaky_replace):
                atomic_replace(src, dst, retries=5, base_delay=0.001)
            self.assertEqual(calls["count"], 3)
            self.assertEqual(dst.read_text(encoding="utf-8"), "ok")

    def test_interprocess_lock_serializes_concurrent_threads(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "counter.json"
            atomic_write_json(target, {"count": 0})
            tlock = threading.Lock()
            errors: list[Exception] = []

            def worker() -> None:
                try:
                    for _ in range(10):
                        with interprocess_lock(target, prefix="codex-test-lock", thread_lock=tlock):
                            data = json.loads(target.read_text(encoding="utf-8"))
                            data["count"] += 1
                            atomic_write_json(target, data)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(4)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()

            self.assertEqual(errors, [])
            self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["count"], 40)

    def test_atomic_write_text_preserves_content(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "sub" / "launcher.pyw"
            atomic_write_text(target, "print('ok')\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "print('ok')\n")

    def test_atomic_replace_before_attempt_detects_concurrent_edit_during_retry(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.tmp"
            dst = Path(td) / "AGENTS.md"
            src.write_text("stale update", encoding="utf-8")
            dst.write_text("original", encoding="utf-8")
            attempts = {"n": 0}

            def flaky_replace(a, b):
                attempts["n"] += 1
                if attempts["n"] == 1:
                    # Simulate external editor modifying dst during backoff
                    dst.write_text("user concurrent edit", encoding="utf-8")
                    raise PermissionError("locked")
                raise AssertionError("Should not replace after concurrent edit")

            def verify() -> None:
                if dst.read_text(encoding="utf-8") != "original":
                    raise OSError("AGENTS.md changed concurrently.")

            with mock.patch.object(os, "name", "nt"), mock.patch("os.replace", side_effect=flaky_replace):
                with self.assertRaisesRegex(OSError, "changed concurrently"):
                    atomic_replace(src, dst, retries=5, base_delay=0.001, before_attempt=verify)
            self.assertEqual(dst.read_text(encoding="utf-8"), "user concurrent edit")

    def test_interprocess_lock_ensure_nonempty_and_respect_umask(self) -> None:
        import stat

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "state.json"
            lock_path = Path(td) / "state.json.lock"
            with interprocess_lock(target, lock_path=lock_path, ensure_nonempty=True):
                if os.name == "nt":
                    self.assertEqual(lock_path.stat().st_size, 1)
            if os.name == "nt":
                self.assertEqual(lock_path.read_bytes(), b"0")

            opened_modes: list[int] = []
            real_open = os.open

            def spy_open(path_arg, flags, mode=0o777, *a, **kw):
                opened_modes.append(mode)
                return real_open(path_arg, flags, mode, *a, **kw)

            with mock.patch("os.open", side_effect=spy_open):
                atomic_write_json(target, {"ok": True}, respect_umask=True)
            self.assertEqual(opened_modes, [0o666])
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True})
            if os.name != "nt":
                cur_umask = os.umask(0o022)
                try:
                    os.umask(cur_umask)
                    expected_mode = 0o666 & ~cur_umask
                    self.assertEqual(stat.S_IMODE(target.stat().st_mode), expected_mode)
                finally:
                    os.umask(cur_umask)


if __name__ == "__main__":
    unittest.main()
