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
        _git(self.seed, "remote", "add", "origin", str(self.remote))
        _git(self.seed, "push", "-u", "origin", "main")

        _git(self.root, "clone", str(self.remote), str(self.local))
        _git(self.local, "config", "user.name", "Tester")
        _git(self.local, "config", "user.email", "tester@example.com")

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
        _git(self.seed, "push", "origin", "main")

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
        _git(self.seed, "push", "origin", "main")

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
        _git(self.seed, "push", "origin", "main")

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


if __name__ == "__main__":
    unittest.main()
