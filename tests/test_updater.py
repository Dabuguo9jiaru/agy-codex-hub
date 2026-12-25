import subprocess
import tempfile
import unittest
from pathlib import Path

from codex_mcp.updater import apply_update, check_for_updates


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


class TestUpdater(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.remote = self.root / "remote.git"
        self.seed = self.root / "seed"
        self.local = self.root / "local"

        self.remote.mkdir()
        _git(self.remote, "init", "--bare")
        _git(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")

        self.seed.mkdir()
        _git(self.seed, "init")
        _git(self.seed, "config", "user.name", "Tester")
        _git(self.seed, "config", "user.email", "tester@example.com")
        _git(self.seed, "checkout", "-b", "main")
        (self.seed / "README.md").write_text("hello\n", encoding="utf-8")
        _git(self.seed, "add", "README.md")
        _git(self.seed, "commit", "-m", "init commit")
        self._advance_remote()

        _git(self.root, "clone", str(self.remote), str(self.local))
        _git(self.local, "config", "user.name", "Tester")
        _git(self.local, "config", "user.email", "tester@example.com")

    def _advance_remote(self) -> None:
        _git(self.remote, "fetch", str(self.seed), "refs/heads/main:refs/heads/main")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_up_to_date_and_detects_new_upstream_commits(self) -> None:
        initial = check_for_updates(self.local, fetch=True)
        self.assertTrue(initial["ok"])
        self.assertTrue(initial["supported"])
        self.assertFalse(initial["has_update"])
        self.assertEqual(initial["behind_count"], 0)

        # Push a new commit to remote from seed repo.
        (self.seed / "run_server.py").write_text("# v2\n", encoding="utf-8")
        (self.seed / "ui" / "dist").mkdir(parents=True, exist_ok=True)
        (self.seed / "ui" / "dist" / "sidebar.html").write_text("<html></html>\n", encoding="utf-8")
        _git(self.seed, "add", ".")
        _git(self.seed, "commit", "-m", "feat: add backend and ui update")
        self._advance_remote()

        checked = check_for_updates(self.local, fetch=True)
        self.assertTrue(checked["ok"])
        self.assertTrue(checked["has_update"])
        self.assertEqual(checked["behind_count"], 1)
        self.assertTrue(checked["can_fast_forward"])
        self.assertEqual(len(checked["commits"]), 1)
        self.assertEqual(checked["commits"][0]["subject"], "feat: add backend and ui update")

    def test_dirty_worktree_blocks_apply_update(self) -> None:
        (self.seed / "README.md").write_text("hello v2\n", encoding="utf-8")
        _git(self.seed, "add", "README.md")
        _git(self.seed, "commit", "-m", "docs: update readme")
        self._advance_remote()

        # Dirty local file.
        (self.local / "README.md").write_text("local edit\n", encoding="utf-8")
        res = apply_update(self.local)
        self.assertFalse(res["ok"])
        self.assertFalse(res["updated"])
        self.assertEqual(res["reason"], "dirty_worktree")
        self.assertEqual((self.local / "README.md").read_text(encoding="utf-8"), "local edit\n")

    def test_clean_worktree_fast_forwards_and_classifies_changes(self) -> None:
        (self.seed / "run_server.py").write_text("# updated backend\n", encoding="utf-8")
        (self.seed / "ui" / "dist").mkdir(parents=True, exist_ok=True)
        (self.seed / "ui" / "dist" / "dashboard.html").write_text("<html>v2</html>\n", encoding="utf-8")
        (self.seed / "examples" / "rules").mkdir(parents=True, exist_ok=True)
        (self.seed / "examples" / "rules" / "codex-orchestrator.md").write_text("# rule\n", encoding="utf-8")
        _git(self.seed, "add", ".")
        _git(self.seed, "commit", "-m", "feat: update backend ui and examples")
        self._advance_remote()

        res = apply_update(self.local)
        self.assertTrue(res["ok"])
        self.assertTrue(res["updated"])
        self.assertTrue(res["backend_updated"])
        self.assertTrue(res["ui_updated"])
        self.assertTrue(res["examples_updated"])
        self.assertTrue(res["restart_required"])
        self.assertFalse(res["has_update"])
        self.assertEqual((self.local / "run_server.py").read_text(encoding="utf-8"), "# updated backend\n")

    def test_non_git_directory_returns_unsupported(self) -> None:
        plain = self.root / "plain_dir"
        plain.mkdir()
        res = check_for_updates(plain, fetch=False)
        self.assertFalse(res["ok"])
        self.assertFalse(res["supported"])
        self.assertEqual(res["reason"], "not_git_repo")
        self.assertEqual(res["update_mode"], "release")

    def test_git_not_found_is_not_reported_as_not_git_repo(self) -> None:
        from unittest.mock import patch

        plain = self.root / "no_git_bin"
        plain.mkdir()
        with patch("codex_mcp.updater._run_git", return_value=(127, "", "git executable not found in PATH")):
            res = check_for_updates(plain, fetch=False)
        self.assertFalse(res["ok"])
        self.assertFalse(res["supported"])
        self.assertEqual(res["reason"], "git_not_found")

    def test_git_dubious_ownership_reports_git_error(self) -> None:
        from unittest.mock import patch

        plain = self.root / "owned_elsewhere"
        plain.mkdir()
        (plain / ".git").mkdir()
        with patch("codex_mcp.updater._run_git", return_value=(128, "", "fatal: detected dubious ownership in repository")):
            res = check_for_updates(plain, fetch=False)
        self.assertFalse(res["ok"])
        self.assertFalse(res["supported"])
        self.assertEqual(res["reason"], "git_error")

    def test_non_git_fetch_falls_back_to_github_release(self) -> None:
        from unittest.mock import patch

        plain = self.root / "zip_install"
        plain.mkdir()
        with patch(
            "codex_mcp.updater._check_github_release",
            return_value={
                "ok": True,
                "latest_version": "99.0.0",
                "release_url": "https://github.com/Dabuguo9jiaru/agy-codex-hub/releases/tag/v99.0.0",
                "published_at": "2026-12-24",
                "has_update": True,
            },
        ):
            checked = check_for_updates(plain, fetch=True)
            applied = apply_update(plain)
        self.assertTrue(checked["ok"])
        self.assertFalse(checked["supported"])
        self.assertEqual(checked["reason"], "not_git_repo")
        self.assertEqual(checked["update_mode"], "release")
        self.assertTrue(checked["has_update"])
        self.assertEqual(checked["latest_version"], "99.0.0")
        self.assertFalse(applied["ok"])
        self.assertFalse(applied["updated"])
        self.assertEqual(applied["reason"], "not_git_repo")

    def test_nested_plain_dir_inside_parent_git_repo_is_not_treated_as_git_repo(self) -> None:
        nested = self.local / "extracted_plugin"
        nested.mkdir()
        res = check_for_updates(nested, fetch=False)
        self.assertFalse(res["ok"])
        self.assertFalse(res["supported"])
        self.assertEqual(res["reason"], "not_git_repo")
        self.assertEqual(res["update_mode"], "release")

    def test_github_api_rate_limit_falls_back_to_release_redirect(self) -> None:
        import urllib.error
        from unittest.mock import patch

        from codex_mcp.updater import _check_github_release

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def geturl(self) -> str:
                return "https://github.com/Dabuguo9jiaru/agy-codex-hub/releases/tag/v99.1.0"

        def _fake_urlopen(req, timeout=10):
            if "api.github.com" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 403, "rate limit exceeded", {}, None)
            return _FakeResp()

        with patch("codex_mcp.updater.urllib.request.urlopen", side_effect=_fake_urlopen):
            rel = _check_github_release(timeout_sec=5)
        self.assertTrue(rel["ok"])
        self.assertEqual(rel["latest_version"], "99.1.0")
        self.assertTrue(rel["has_update"])
        self.assertTrue(rel["release_url"].endswith("/releases/tag/v99.1.0"))

    def test_reads_updated_version_from_disk_without_restarting_process(self) -> None:
        ver_dir = self.local / "codex_mcp"
        ver_dir.mkdir(parents=True, exist_ok=True)
        (ver_dir / "__version__.py").write_text('__version__ = "9.9.9"\n', encoding="utf-8")
        checked = check_for_updates(self.local, fetch=False)
        self.assertTrue(checked["ok"])
        self.assertEqual(checked["current_version"], "9.9.9")

    def test_update_key_cache_and_invalidation_on_apply(self) -> None:
        from unittest.mock import patch

        from codex_mcp import updater as upd_mod
        from codex_mcp.updater import clear_update_cache

        clear_update_cache()
        ver_dir = self.seed / "codex_mcp"
        ver_dir.mkdir(parents=True, exist_ok=True)
        (ver_dir / "__version__.py").write_text('__version__ = "9.10.0"\n', encoding="utf-8")
        _git(self.seed, "add", "codex_mcp/__version__.py")
        _git(self.seed, "commit", "-m", "release v9.10.0")
        self._advance_remote()

        real_run_git = upd_mod._run_git
        fetch_calls = 0

        def _counting_run_git(repo_root, args, *, timeout_sec=20):
            nonlocal fetch_calls
            if args and args[0] == "fetch":
                fetch_calls += 1
            return real_run_git(repo_root, args, timeout_sec=timeout_sec)

        with patch.object(upd_mod, "_run_git", side_effect=_counting_run_git):
            first = check_for_updates(self.local, fetch=True, force=False)
            self.assertTrue(first["ok"])
            self.assertTrue(first["has_update"])
            self.assertEqual(first["latest_version"], "9.10.0")
            self.assertEqual(first["update_key"], f"v9.10.0@{first['remote_commit']}")
            self.assertEqual(fetch_calls, 1)

            # Cached background read returns the same result WITHOUT calling git fetch again
            cached = check_for_updates(self.local, fetch=True, force=False)
            self.assertEqual(cached["update_key"], first["update_key"])
            self.assertEqual(fetch_calls, 1)

            # force=True bypasses cache and fetches fresh
            forced = check_for_updates(self.local, fetch=True, force=True)
            self.assertEqual(forced["update_key"], first["update_key"])
            self.assertEqual(fetch_calls, 2)

            # Same remote version (9.10.0) with a newer commit produces a distinct update_key
            (self.seed / "README.md").write_text("hotfix under 9.10.0\n", encoding="utf-8")
            _git(self.seed, "add", "README.md")
            _git(self.seed, "commit", "-m", "fix: hotfix under 9.10.0")
            self._advance_remote()

            second = check_for_updates(self.local, fetch=True, force=True)
            self.assertTrue(second["ok"])
            self.assertEqual(second["latest_version"], "9.10.0")
            self.assertNotEqual(second["remote_commit"], first["remote_commit"])
            self.assertEqual(second["update_key"], f"v9.10.0@{second['remote_commit']}")
            self.assertNotEqual(second["update_key"], first["update_key"])

        # Concurrent invalidation: if clear_update_cache() runs mid-check, stale result is NOT cached
        clear_update_cache()
        injected = False

        def _interleaving_run_git(repo_root, args, *, timeout_sec=20):
            nonlocal injected
            res = real_run_git(repo_root, args, timeout_sec=timeout_sec)
            if not injected and args and args[0] == "fetch":
                injected = True
                clear_update_cache()
            return res

        with patch.object(upd_mod, "_run_git", side_effect=_interleaving_run_git):
            stale_race = check_for_updates(self.local, fetch=True, force=False)
            self.assertTrue(stale_race["has_update"])
        self.assertEqual(upd_mod._UPDATE_CHECK_CACHE, {})

        # Applying clears the cache so subsequent cached checks reflect up-to-date state
        applied = apply_update(self.local)
        self.assertTrue(applied["ok"])
        self.assertTrue(applied["updated"])
        self.assertEqual(applied["update_key"], "")

        after = check_for_updates(self.local, fetch=True, force=False)
        self.assertTrue(after["ok"])
        self.assertFalse(after["has_update"])
        self.assertEqual(after["update_key"], "")


if __name__ == "__main__":
    unittest.main()
