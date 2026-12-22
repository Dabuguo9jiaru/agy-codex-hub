"""Local-only tests of the global AGENTS.md contract and MCP boundary."""

from codecs import BOM_UTF8
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import run_server
from codex_mcp import global_rules as rules
from codex_mcp.account_pool import AccountPoolStore
from codex_mcp.client import CodexAppServerClient


START = "<!-- agy-codex-hub:anti-defensive:v1:start -->"
END = "<!-- agy-codex-hub:anti-defensive:v1:end -->"
BLOCK = f"{START}\n{rules.RULE_MARKDOWN}\n{END}\n"
TOOL = "codex-app-global-rules"


class GlobalRulesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / ".codex"
        self.path = self.home / "AGENTS.md"
        self.accounts = AccountPoolStore.normalize_accounts(None)
        self.enterContext(mock.patch.dict(os.environ, {"CODEX_HOME": ""}))

    def manage(self, action="status", scope="all"):
        return rules.manage_global_rules(self.accounts, self.accounts[0]["id"], action=action,
                                         scope=scope, home_dir=self.root)

    def write(self, text):
        self.home.mkdir(exist_ok=True)
        self.path.write_bytes(text.encode("utf-8"))

    def test_status_schema_creation_and_idempotency(self):
        result = self.manage()
        self.assertFalse(self.home.exists())
        self.assertEqual(set(result), set(
            "ok action scope outcome rule_id rule_version rule_title_zh rule_title_en rule_points_zh "
            "rule_points_en rule_markdown budget_bytes summary_status counts can_apply can_adopt_manual "
            "can_remove targets message".split()
        ))
        self.assertEqual(set(result["targets"][0]), set(
            "path codex_home is_default_home account_ids account_labels has_disabled_only exists before_status "
            "status changed size_bytes over_budget managed_version manual_equivalent override_file_present "
            "warnings error".split()
        ))
        self.assertEqual(result["counts"], dict(total=1, missing=1, managed_current=0, managed_outdated=0,
                                                manual_present=0, conflict=0, skipped=0, error=0, changed=0))
        self.assertEqual(result["summary_status"], "missing")
        self.assertTrue(result["can_apply"])
        self.assertFalse(result["can_remove"])
        self.assertEqual(len(result["rule_points_en"]), 5)
        self.assertEqual(len(result["rule_points_zh"]), 5)
        self.assertEqual(result["rule_markdown"].splitlines(), [
            "## 反过度防御与精简实现（Anti-Defensive Coding）", *("- " + p for p in result["rule_points_zh"])
        ])
        applied = self.manage("apply")
        self.assertEqual(applied["summary_status"], "applied")
        self.assertEqual(applied["counts"]["changed"], 1)
        self.assertTrue(applied["can_remove"])
        self.assertFalse(applied["can_apply"])
        target = applied["targets"][0]
        self.assertEqual(target["before_status"], "missing")
        self.assertEqual(target["managed_version"], "v1")
        expected = ("# 全局行为红线（Codex）\n\n" + BLOCK).encode()
        self.assertEqual(self.path.read_bytes(), expected)
        self.assertEqual(target["size_bytes"], len(expected))
        with mock.patch.object(os, "replace") as replace:
            self.assertEqual(self.manage("apply")["outcome"], "unchanged")
            replace.assert_not_called()
        self.assertEqual(self.path.read_bytes(), expected)

    def test_append_and_remove(self):
        original = "# My rules\n\n## Keep\n- trailing spaces  \n"
        self.write(original)
        self.manage("apply")
        self.assertEqual(self.path.read_bytes(), (original + "\n" + BLOCK).encode())
        removed = self.manage("remove")
        self.assertEqual(removed["summary_status"], "missing")
        self.assertEqual(self.path.read_bytes(), original.encode())
        self.assertEqual(self.manage("remove")["outcome"], "unchanged")

    def test_upgrade_and_remove_only_the_managed_span(self):
        before, after = "# Before\n\n", "\n## After\n- untouched\n"
        for old in (BLOCK.replace(":v1:", ":v0.2-beta_1:"), f"{START}\nold body\n{END}\n"):
            with self.subTest(old=old[:48]):
                self.write(before + old + after)
                status = self.manage()
                self.assertEqual(status["summary_status"], "outdated")
                self.assertTrue(status["can_apply"] and status["can_remove"])
                self.assertEqual(self.manage("adopt_manual")["outcome"], "unchanged")
                self.assertEqual(self.manage("apply")["targets"][0]["before_status"], "managed_outdated")
                self.assertEqual(self.path.read_bytes(), (before + BLOCK + after).encode())
                self.manage("remove")
                self.assertEqual(self.path.read_bytes(), (before + after.lstrip()).encode())
                self.write(before + old + after)
                self.manage("remove")
                self.assertEqual(self.path.read_bytes(), (before + after.lstrip()).encode())

    def test_manual_rules_require_explicit_adoption(self):
        before = "# Before\n- keep\n\n"
        equivalent = rules.RULE_MARKDOWN.replace("## ", "##  3.   ").replace("\n- ", "\n  -   ")
        custom = "## anti-defensive CODING & My Rules\n### Detail\n- custom\n~~~md\n## Example\n~~~"
        for manual, match, after in ((equivalent, True, "## Next\n- keep"), (custom, False, "# Next\n- keep")):
            with self.subTest(equivalent=match):
                original = (before + manual + "\n\n" + after).replace("\n", "\r\n").encode()
                self.home.mkdir(exist_ok=True)
                self.path.write_bytes(original)
                for action in ("status", "apply", "remove"):
                    result = self.manage(action)
                    self.assertEqual(result["summary_status"], "manual")
                    self.assertEqual(result["targets"][0]["manual_equivalent"], match)
                    self.assertTrue(result["can_adopt_manual"])
                    self.assertFalse(result["can_apply"] or result["can_remove"])
                    self.assertEqual(self.path.read_bytes(), original)
                adopted = self.manage("adopt_manual")
                self.assertEqual(adopted["summary_status"], "applied")
                self.assertEqual(adopted["counts"]["changed"], 1)
                expected = (before + BLOCK + "\n" + after).replace("\n", "\r\n")
                self.assertEqual(self.path.read_bytes(), expected.encode())

    def test_conflicts_are_never_written(self):
        for body in (
            START, END, BLOCK * 2, f"{START}\n{START}\n{END}\n{END}", f"{END}\n{START}",
            f"{START}\n{END.replace('v1', 'v2')}", "prefix " + BLOCK, BLOCK.strip() + " suffix",
            START + END, f"{START}\n{START}", f"{END}\n{END}",
        ):
            with self.subTest(body=body[:90]):
                self.write("## Anti-Defensive Coding\n" + body)
                original = self.path.read_bytes()
                for action in ("status", "apply", "adopt_manual", "remove"):
                    result = self.manage(action)
                    self.assertEqual(result["summary_status"], "conflict")
                    self.assertEqual(result["counts"]["changed"], 0)
                    self.assertFalse(result["can_apply"] or result["can_remove"] or result["can_adopt_manual"])
                    self.assertEqual(self.path.read_bytes(), original)

    def test_fenced_examples_are_ignored(self):
        original = (
            f"  ````markdown\n```\n{BLOCK}## Anti-Defensive Coding\n````\n"
            f"~~~md\n{END}\n## 3. 反过度防御与精简实现\n~~~~\n"
        )
        self.write(original)
        self.assertEqual(self.manage()["summary_status"], "missing")
        self.assertEqual(self.manage("apply")["summary_status"], "applied")
        self.manage("remove")
        self.assertEqual(self.path.read_bytes(), original.encode())

    def test_bom_only_stripped_on_write_and_crlf_preserved(self):
        original = BOM_UTF8 + b"# Before\r\n"
        self.home.mkdir()
        self.path.write_bytes(original)
        self.assertEqual(self.manage()["targets"][0]["warnings"], [])
        self.assertEqual(self.path.read_bytes(), original)
        applied = self.manage("apply")["targets"][0]
        self.assertEqual(applied["warnings"], ["bom_stripped"])
        expected = b"# Before\r\n\r\n" + BLOCK.replace("\n", "\r\n").encode()
        self.assertEqual(self.path.read_bytes(), expected)
        self.path.write_bytes(BOM_UTF8 + expected)
        self.assertEqual(self.manage("apply")["outcome"], "unchanged")
        self.assertEqual(self.path.read_bytes(), BOM_UTF8 + expected)

    def test_non_utf8_fails_closed(self):
        self.home.mkdir()
        self.path.write_bytes(b"\xff\xfeinvalid")
        for action in ("status", "apply", "adopt_manual", "remove"):
            result = self.manage(action)
            self.assertEqual(result["outcome"], "failed")
            self.assertEqual(result["summary_status"], "error")
            self.assertIn("utf-8", result["targets"][0]["error"])
            self.assertEqual(self.path.read_bytes(), b"\xff\xfeinvalid")

    def test_file_symlink_rejected_before_resolve(self):
        self.write("# untouched")
        lstat = os.lstat

        def linked(path, *args, **kwargs):
            if Path(path) == self.path:
                return SimpleNamespace(st_mode=stat.S_IFLNK)
            return lstat(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", linked), mock.patch.object(Path, "resolve") as resolve:
            self.assertEqual(self.manage("apply")["summary_status"], "error")
            resolve.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b"# untouched")

    def test_home_junction_or_symlink_rejected(self):
        destination = self.root / "outside"
        destination.mkdir()
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(destination), str(self.home))
        else:
            self.home.symlink_to(destination, target_is_directory=True)
        self.assertEqual(self.manage("apply")["summary_status"], "error")
        self.assertFalse((destination / "AGENTS.md").exists())

    def test_multiple_accounts_env_dedupe_disabled_and_missing_custom(self):
        shared, disabled, missing = (self.root / name for name in ("shared", "disabled", "missing"))
        shared.mkdir()
        disabled.mkdir()
        os.environ["CODEX_HOME"] = str(shared)
        self.accounts = AccountPoolStore.normalize_accounts([
            {"id": "a", "label": "Env"}, {"id": "b", "codex_home": str(shared / ".." / "shared"), "enabled": False},
            {"id": "c", "codex_home": str(disabled), "enabled": False}, {"id": "d", "codex_home": str(missing)},
        ])
        active = self.manage(scope="active")["targets"]
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["account_ids"], ["a"])
        self.assertEqual(active[0]["codex_home"], str(shared))
        result = self.manage("apply")
        self.assertEqual(result["outcome"], "partial")
        self.assertEqual(result["summary_status"], "partial")
        self.assertEqual(result["counts"]["changed"], 3)
        by_home = {Path(t["codex_home"]): t for t in result["targets"]}
        self.assertEqual(set(by_home), {shared, disabled, missing, self.home})
        self.assertEqual(by_home[shared]["account_ids"], ["a", "b"])
        self.assertEqual(by_home[shared]["account_labels"], ["Env", "b"])
        self.assertFalse(by_home[shared]["has_disabled_only"])
        self.assertTrue(by_home[disabled]["has_disabled_only"])
        self.assertTrue(by_home[self.home]["is_default_home"])
        self.assertEqual(by_home[missing]["status"], "skipped")
        self.assertEqual(by_home[missing]["warnings"], ["missing_custom_home"])
        self.assertFalse(missing.exists())

    def test_override_and_utf8_budget_warnings(self):
        self.write("文" * 10922 + "ab")
        override = self.home / "AGENTS.override.md"
        override.write_bytes(b" \t\n")
        self.assertEqual(self.manage()["targets"][0]["warnings"], [])
        override.write_bytes(b"# override")
        for action in ("apply", "status"):
            target = self.manage(action)["targets"][0]
            self.assertTrue(target["override_file_present"] and target["over_budget"])
            self.assertEqual(target["size_bytes"], self.path.stat().st_size)
            self.assertCountEqual(target["warnings"], ["override_shadowing", "over_32kib_budget"])
        self.assertFalse(self.manage("remove")["targets"][0]["over_budget"])
        self.assertEqual(override.read_bytes(), b"# override")
        override.write_bytes(b"\xff\xfeoverride")
        non_utf8_override = self.manage("status")["targets"][0]
        self.assertEqual(non_utf8_override["status"], "missing")
        self.assertTrue(non_utf8_override["override_file_present"])
        self.assertIn("override_shadowing", non_utf8_override["warnings"])

    def test_concurrent_edit_and_replace_failure_leave_no_temp_files(self):
        self.write("original")
        read = Path.read_bytes

        def edit_after_read(path):
            data = read(path)
            path.write_bytes(b"concurrent edit")
            return data

        with mock.patch.object(Path, "read_bytes", edit_after_read):
            result = self.manage("apply")
        self.assertIn("concurrent", result["targets"][0]["error"])
        self.assertEqual(self.path.read_bytes(), b"concurrent edit")
        with mock.patch.object(os, "replace", side_effect=PermissionError("denied")):
            self.assertEqual(self.manage("apply")["summary_status"], "error")
        self.assertEqual(list(self.home.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), b"concurrent edit")

    def test_client_status_never_persists_active_account(self):
        state = self.root / "accounts.json"
        client = CodexAppServerClient.__new__(CodexAppServerClient)
        client.account_pool = AccountPoolStore(state)
        client.get_prefs = mock.Mock(return_value={"codex_accounts": [{"id": "other", "codex_home": str(self.home)}]})
        with mock.patch.object(Path, "home", return_value=self.root):
            result = client.manage_global_rules(scope="active")
        self.assertEqual(result["targets"][0]["account_ids"], ["other"])
        self.assertEqual(client.account_pool._state["active_account_id"], "default")
        self.assertFalse(state.exists())
        self.assertFalse(self.home.exists())

    def test_mcp_schema_validation_and_dispatch(self):
        client = mock.Mock()
        tools = run_server.handle_message(client, {"method": "tools/list"})["tools"]
        tool = next(t for t in tools if t["name"] == TOOL)
        self.assertEqual(tool["_meta"]["ui"]["visibility"], ["app"])
        self.assertFalse(tool["inputSchema"]["additionalProperties"])
        self.assertFalse(tool["annotations"]["readOnlyHint"])
        self.assertTrue(tool["annotations"]["destructiveHint"] and tool["annotations"]["idempotentHint"])

        def call(args):
            return run_server.handle_message(client, {"method": "tools/call", "params": {"name": TOOL, "arguments": args}})

        for args in ({"action": "delete"}, {"scope": "ALL"}, {"action": None}, {"scope": []}, {"path": "x"}):
            self.assertTrue(call(args)["isError"])
        client.manage_global_rules.assert_not_called()
        client.manage_global_rules.side_effect = self.manage
        self.assertEqual(call({})["structuredContent"]["summary_status"], "missing")
        client.manage_global_rules.assert_called_once_with(action="status", scope="all")
        for action in ("apply", "adopt_manual", "remove"):
            result = call({"action": action, "scope": "active"})
            client.manage_global_rules.assert_called_with(action=action, scope="active")
            self.assertIn("Codex Global Rules", result["content"][0]["text"])
            self.assertEqual(result["structuredContent"]["action"], action)
