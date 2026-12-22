"""Tests for cached UI resource loading and hot-reload chunking."""

from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from codex_mcp.server.resources import (
    clear_ui_resource_cache,
    get_ui_cache_parse_count,
)
import run_server


class TestServerResourcesCache(unittest.TestCase):
    def setUp(self) -> None:
        clear_ui_resource_cache()

    def tearDown(self) -> None:
        clear_ui_resource_cache()

    def test_multi_chunk_reads_parse_and_hash_once_per_version(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dist = Path(td)
            js_body = "console.log('" + ("A" * 400_000) + "');"
            html = f"<!doctype html><html><body><script type=\"module\">\n{js_body}\n</script></body></html>"
            (dist / "sidebar.html").write_text(html, encoding="utf-8")

            with mock.patch.object(run_server, "UI_DIST_DIR", dist):
                first = run_server._read_ui_bundle_chunk("sidebar", 0)
                total = first["total_chunks"]
                self.assertGreaterEqual(total, 3)
                parts = [first["chunk"]]
                for idx in range(1, total):
                    chunk = run_server._read_ui_bundle_chunk("sidebar", idx)
                    self.assertEqual(chunk["build_hash"], first["build_hash"])
                    parts.append(chunk["chunk"])
                self.assertEqual("".join(parts), js_body)
                self.assertEqual(first["build_hash"], hashlib.sha256(js_body.encode("utf-8")).hexdigest()[:12])
                # All chunks served from a single parse/hash!
                self.assertEqual(get_ui_cache_parse_count(), 1)

                # Updating the file on disk invalidates cache cleanly
                time.sleep(0.02)
                js_body_v2 = "console.log('" + ("B" * 400_005) + "');"
                html_v2 = f"<!doctype html><html><body><script type=\"module\">\n{js_body_v2}\n</script></body></html>"
                (dist / "sidebar.html").write_text(html_v2, encoding="utf-8")
                updated = run_server._read_ui_bundle_chunk("sidebar", 0)
                self.assertEqual(updated["build_hash"], hashlib.sha256(js_body_v2.encode("utf-8")).hexdigest()[:12])
                self.assertNotEqual(updated["build_hash"], first["build_hash"])
                self.assertEqual(get_ui_cache_parse_count(), 2)

    def test_concurrent_chunk_reads_are_consistent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dist = Path(td)
            js_body = "const x = '" + ("C" * 380_000) + "';"
            (dist / "dashboard.html").write_text(
                f"<!doctype html><html><body><script>{js_body}</script></body></html>",
                encoding="utf-8",
            )
            results: list[dict] = []
            errors: list[Exception] = []

            def worker(idx: int) -> None:
                try:
                    results.append(run_server._read_ui_bundle_chunk("dashboard", idx))
                except Exception as exc:
                    errors.append(exc)

            with mock.patch.object(run_server, "UI_DIST_DIR", dist):
                threads = [threading.Thread(target=worker, args=(i % 3,)) for i in range(9)]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join()

            self.assertEqual(errors, [])
            self.assertEqual(len(results), 9)
            self.assertEqual(len({r["build_hash"] for r in results}), 1)
            self.assertEqual(get_ui_cache_parse_count(), 1)


if __name__ == "__main__":
    unittest.main()
