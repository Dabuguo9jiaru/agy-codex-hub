"""Tests for AGY structured handoff, 3-mode auto-resume, safe model fallback, and session override cloning."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error
import urllib.request

from codex_mcp import agy_tools
from codex_mcp.agy.auto_switch import AutoSwitchController, AutoSwitchStore, resolve_auto_resume_patch
from codex_mcp.agy.handoff import (
    build_structured_handoff_prompt,
    extract_transcript_handoff,
    is_valid_conversation_uuid,
    resolve_model_fallback_tier,
)
from codex_mcp.agy.host_api import LocalHostClient, create_conversation_with_prompt
from codex_mcp.agy.service import AgyService
from codex_mcp.prefs import clone_session_override, read_prefs, write_prefs

OLD = "old@example.com"
NEW = "new@example.com"
SRC_UUID = "323ff979-1006-488b-99f3-2b4d7b76a9a0"
DST_UUID = "fec634fe-7fcd-4e18-90a5-bb25accd4220"


def _write_transcript(brain_dir: Path, conv_id: str, rows: list[dict]) -> Path:
    log_path = brain_dir / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return log_path


class HandoffExtractionTests(unittest.TestCase):
    def test_uuid_validation_and_traversal_rejected(self):
        self.assertTrue(is_valid_conversation_uuid(SRC_UUID))
        self.assertFalse(is_valid_conversation_uuid("source"))
        self.assertFalse(is_valid_conversation_uuid("../etc/passwd"))
        self.assertFalse(is_valid_conversation_uuid(""))
        with tempfile.TemporaryDirectory() as tmp:
            res = extract_transcript_handoff("../escape", brain_dir=Path(tmp))
            self.assertFalse(res["available"])

    def test_extracts_full_request_attachments_steps_files_gates_and_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brain = root / "brain"
            att_ok = root / "design.png"
            att_ok.write_bytes(b"png")
            att_missing = root / "missing.png"

            long_body = (
                "请帮我重构 AGY 切号模块并加上图标 /holistic-fix "
                + ("详细需求说明" * 120)
                + " Authorization: Bearer sk-secret1234567890abcdef api_key=my_secret_key_999"
            )
            rows = [
                {
                    "type": "USER_INPUT",
                    "content": f"<USER_REQUEST>\n{long_body}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nnow\n</ADDITIONAL_METADATA>",
                    "media": [
                        {"mime_type": "image/png", "uri": att_ok.as_posix()},
                        {"mime_type": "image/png", "uri": att_missing.as_posix()},
                        {"mime_type": "image/png", "uri": "relative/path.png"},
                    ],
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "model": "gemini-4-neon-high",
                    "tool_calls": [
                        {
                            "name": "update_steps",
                            "args": {
                                "steps": json.dumps([
                                    {"status": "done", "title": "Inspect code"},
                                    {"status": "in_progress", "title": "Edit ya29.secret_token_xyz"},
                                    {"status": "pending", "title": "Run tests"},
                                ])
                            },
                        },
                        {"name": "read_file", "args": {"Path": json.dumps("e:/repo/a.py")}},
                        {"name": "edit_file", "args": {"Path": json.dumps("e:/repo/b.py")}},
                    ],
                    "response": "已完成第一阶段诊断，等待确认。",
                },
            ]
            _write_transcript(brain, SRC_UUID, rows)

            extracted = extract_transcript_handoff(SRC_UUID, brain_dir=brain)
            self.assertTrue(extracted["available"])
            self.assertEqual(extracted["exactModel"], "gemini-4-neon-high")
            self.assertIn("重构 AGY 切号模块", extracted["lastUserRequest"])
            self.assertGreater(len(extracted["lastUserRequest"]), 450)
            self.assertNotIn("sk-secret1234567890abcdef", extracted["lastUserRequest"])
            self.assertNotIn("my_secret_key_999", extracted["lastUserRequest"])
            self.assertEqual(len(extracted["attachments"]), 1)
            self.assertTrue(extracted["attachments"][0]["uri"].endswith("design.png"))
            self.assertEqual(len(extracted["steps"]), 3)
            self.assertNotIn("ya29.secret_token_xyz", extracted["steps"][1]["title"])
            self.assertEqual(extracted["writtenFiles"], ["e:/repo/b.py"])
            self.assertEqual(extracted["readFiles"], ["e:/repo/a.py"])
            self.assertEqual(extracted["gateCommands"], ["/holistic-fix"])

            prompt, primary, fallback = build_structured_handoff_prompt(
                {"sourceConversationId": SRC_UUID, "model": "pro", "lastUserPrompt": "short"},
                brain_dir=brain,
                max_bytes=5120,
            )
            self.assertEqual(primary, "gemini-4-neon-high")
            self.assertEqual(fallback, "pro")
            self.assertLessEqual(len(prompt.encode("utf-8")), 5120)
            self.assertIn(f"[原对话](conversation://{SRC_UUID})", prompt)
            self.assertIn("## 附件与参考文件", prompt)
            self.assertIn("## 流程门禁提醒", prompt)
            self.assertIn("/holistic-fix", prompt)
            self.assertIn("## 中断前进度清单", prompt)
            self.assertIn("e:/repo/b.py", prompt)
            self.assertNotIn("sk-secret1234567890abcdef", prompt)

    def test_utf8_byte_budget_and_full_ascii_request_preserved_when_fitting(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            # 2000 Chinese chars = 6000 UTF-8 bytes -> must stay strictly <= 5120 UTF-8 bytes.
            _write_transcript(brain, SRC_UUID, [
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n" + ("汉" * 2000) + "\n</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high", "tool_calls": []},
            ])
            zh_prompt, _, _ = build_structured_handoff_prompt(
                {"sourceConversationId": SRC_UUID, "model": "pro"}, brain_dir=brain,
            )
            self.assertLessEqual(len(zh_prompt.encode("utf-8")), 5120)

            # 3000 ASCII chars with no heavy optional sections fits cleanly in 5120 bytes -> must NOT be truncated.
            full_ascii = "A" * 1500 + "MIDDLE_MARKER" + "B" * 1487
            _write_transcript(brain, DST_UUID, [
                {"type": "USER_INPUT", "content": f"<USER_REQUEST>\n{full_ascii}\n</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high", "tool_calls": []},
            ])
            ascii_prompt, _, _ = build_structured_handoff_prompt(
                {"sourceConversationId": DST_UUID, "model": "pro"}, brain_dir=brain,
            )
            self.assertLessEqual(len(ascii_prompt.encode("utf-8")), 5120)
            self.assertIn(full_ascii, ascii_prompt)

    def test_multi_turn_gate_preserved_and_fallback_prompt_gate_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            _write_transcript(brain, SRC_UUID, [
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n帮我梳理方案 /grill-me\n</USER_REQUEST>"},
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n答复1：偏向方案A\n</USER_REQUEST>"},
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n答复2：需要兼容旧配置\n</USER_REQUEST>"},
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n答复3：先别改代码\n</USER_REQUEST>"},
            ])
            prompt, _, _ = build_structured_handoff_prompt(
                {"sourceConversationId": SRC_UUID, "model": "pro"}, brain_dir=brain,
            )
            self.assertIn("## 流程门禁提醒", prompt)
            self.assertIn("/grill-me", prompt)

            # Even when transcript is unavailable, gate command in lastUserPrompt still produces gate warning.
            fb_prompt, _, _ = build_structured_handoff_prompt(
                {"sourceConversationId": "source", "model": "pro", "lastUserPrompt": "请先规划 /plan"},
                brain_dir=brain,
            )
            self.assertIn("## 流程门禁提醒", fb_prompt)
            self.assertIn("/plan", fb_prompt)

    def test_cross_turn_model_switch_does_not_inherit_previous_turn_pro_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            _write_transcript(brain, SRC_UUID, [
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n上一轮任务\n</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high", "tool_calls": []},
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n本轮切到 Flash 后首包即耗尽\n</USER_REQUEST>"},
            ])
            # Case A: observation captured exact slug for current turn
            _, primary_a, fallback_a = build_structured_handoff_prompt(
                {"sourceConversationId": SRC_UUID, "model": "flash", "exactModel": "gemini-3-flash-preview"},
                brain_dir=brain,
            )
            self.assertEqual(primary_a, "gemini-3-flash-preview")
            self.assertEqual(fallback_a, "flash")
            # Case B: observation only captured tier 'flash' (proto enum); must NOT inherit previous turn's Pro!
            _, primary_b, fallback_b = build_structured_handoff_prompt(
                {"sourceConversationId": SRC_UUID, "model": "flash"},
                brain_dir=brain,
            )
            self.assertEqual(primary_b, "flash")
            self.assertIsNone(fallback_b)

    def test_rejects_unc_paths_ancestor_symlinks_and_sanitizes_mime_type(self):
        from codex_mcp.agy.handoff import _normalize_local_attachment, _sanitize_mime_type

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brain = root / "brain"
            local_img = root / "shot.png"
            local_img.write_bytes(b"png")
            _write_transcript(brain, SRC_UUID, [
                {
                    "type": "USER_INPUT",
                    "content": "<USER_REQUEST>\n检查附件\n</USER_REQUEST>",
                    "media": [
                        {"mime_type": "image/png; token=sk-secret999999", "uri": local_img.as_posix()},
                        {"mime_type": "image/png", "uri": r"\\evil-server\share\leak.png"},
                        {"mime_type": "image/png", "uri": "//evil-server/share/leak.png"},
                        {"mime_type": "image/png", "uri": "file://evil-server/share/leak.png"},
                    ],
                }
            ])
            extracted = extract_transcript_handoff(SRC_UUID, brain_dir=brain)
            self.assertEqual(len(extracted["attachments"]), 1)
            self.assertEqual(extracted["attachments"][0]["mimeType"], "image/png")
            self.assertNotIn("sk-secret", json.dumps(extracted))
            self.assertEqual(_sanitize_mime_type("image/png; charset=utf-8; api_key=abc"), "image/png")
            self.assertEqual(_sanitize_mime_type("invalid mime with spaces"), "")

            # Top-down ancestor symlink traversal stops at intermediate symlink BEFORE touching leaf!
            checked_paths: list[str] = []
            nested = root / "mid" / "sub" / "file.png"

            def fake_is_symlink(self_path: Path) -> bool:
                checked_paths.append(self_path.name)
                return self_path.name == "mid"

            with patch.object(Path, "is_symlink", fake_is_symlink):
                self.assertIsNone(_normalize_local_attachment(nested.as_posix()))
            self.assertIn("mid", checked_paths)
            self.assertNotIn("sub", checked_paths)
            self.assertNotIn("file.png", checked_paths)

    def test_tail_read_drops_partial_first_line_and_respects_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            filler = [{"type": "GENERIC", "payload": "z" * 400} for _ in range(40)]
            tail = [
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n" + ("核心任务描述 " * 200) + "\n</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "model": "gemini-3-flash-preview", "tool_calls": []},
            ]
            _write_transcript(brain, SRC_UUID, filler + tail)
            extracted = extract_transcript_handoff(SRC_UUID, brain_dir=brain, max_tail_bytes=8192)
            self.assertTrue(extracted["available"])
            self.assertEqual(extracted["exactModel"], "gemini-3-flash-preview")
            self.assertIn("核心任务描述", extracted["lastUserRequest"])
            prompt, primary, fallback = build_structured_handoff_prompt(
                {"sourceConversationId": SRC_UUID, "model": "pro"},
                brain_dir=brain,
                max_bytes=1200,
            )
            self.assertLessEqual(len(prompt.encode("utf-8")), 1200)
            self.assertEqual(primary, "gemini-3-flash-preview")
            self.assertEqual(fallback, "flash")

    def test_symlinked_transcript_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brain = root / "brain"
            outside = root / "outside.jsonl"
            outside.write_text(json.dumps({"type": "USER_INPUT", "content": "secret"}) + "\n", encoding="utf-8")
            log_dir = brain / SRC_UUID / ".system_generated" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            link = log_dir / "transcript.jsonl"
            try:
                os.symlink(outside, link)
            except (OSError, NotImplementedError):
                self.skipTest("Symlinks require elevated privilege on this platform")
            extracted = extract_transcript_handoff(SRC_UUID, brain_dir=brain)
            self.assertFalse(extracted["available"])

    def test_model_tier_resolver(self):
        self.assertEqual(resolve_model_fallback_tier("GEMINI_2_5_FLASH_LITE"), "flash_lite")
        self.assertEqual(resolve_model_fallback_tier("gemini-3-flash-preview"), "flash")
        self.assertEqual(resolve_model_fallback_tier("gemini-4-neon-high"), "pro")
        self.assertEqual(resolve_model_fallback_tier(None), "pro")


class CreateConversationFallbackTests(unittest.TestCase):
    def test_retries_only_on_http_400_or_invalid_argument(self):
        calls: list[dict] = []

        def post(origin, path, body, csrf, timeout):
            calls.append(dict(body))
            if body.get("model") == "gemini-4-neon-high":
                raise RuntimeError('HTTP 400: {"code":"invalid_argument","message":"unknown model"}')
            return {"conversation": {"id": DST_UUID}}

        client = LocalHostClient("http://127.0.0.1:1", "tok", post_fn=post)
        res = create_conversation_with_prompt(
            "continue task",
            model="gemini-4-neon-high",
            fallback_model="pro",
            client=client,
            env={},
        )
        self.assertTrue(res["launched"])
        self.assertEqual(res["conversation_id"], DST_UUID)
        self.assertEqual([c["model"] for c in calls], ["gemini-4-neon-high", "pro"])

    def test_never_retries_on_timeout_or_5xx(self):
        for err in (
            "timed out",
            "HTTP 500: internal error",
            'HTTP 503: {"code":"invalid_argument","message":"upstream proxy error"}',
            "HTTP Error 503: invalid_argument",
            "invalid_argument",
            "HTTP 403: invalid_argument",
            "Connection reset",
        ):
            calls: list[dict] = []

            def post(origin, path, body, csrf, timeout, _err=err):
                calls.append(dict(body))
                raise RuntimeError(_err)

            client = LocalHostClient("http://127.0.0.1:1", "tok", post_fn=post)
            res = create_conversation_with_prompt(
                "continue task",
                model="gemini-4-neon-high",
                fallback_model="pro",
                client=client,
                env={},
            )
            self.assertFalse(res["launched"])
            self.assertEqual(len(calls), 1, f"must not retry on {err!r}")


class PrefsCloneTests(unittest.TestCase):
    def test_clone_session_override_preserves_source_and_skips_existing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefs_path = Path(tmp) / "prefs.json"
            write_prefs(
                prefs_path,
                {"codex_enabled": True, "execution_engine": "pi", "default_profile": "research_writing"},
                session_key=SRC_UUID,
            )
            self.assertTrue(clone_session_override(prefs_path, source_key=SRC_UUID, target_key=DST_UUID))
            dst = read_prefs(prefs_path, session_key=DST_UUID)
            self.assertTrue(dst["has_session_override"])
            self.assertTrue(dst["codex_enabled"])
            self.assertEqual(dst["execution_engine"], "pi")
            self.assertEqual(dst["default_profile"], "research_writing")

            # Source remains intact and target is never overwritten if it already exists.
            write_prefs(prefs_path, {"default_profile": "deep_debugging"}, session_key=DST_UUID)
            self.assertFalse(clone_session_override(prefs_path, source_key=SRC_UUID, target_key=DST_UUID))
            self.assertEqual(read_prefs(prefs_path, session_key=DST_UUID)["default_profile"], "deep_debugging")
            self.assertEqual(read_prefs(prefs_path, session_key=SRC_UUID)["default_profile"], "research_writing")

    def test_clone_skips_safely_at_capacity_without_evicting_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefs_path = Path(tmp) / "prefs.json"
            write_prefs(prefs_path, {"codex_enabled": False}, session_key="sess-existing-001")
            write_prefs(prefs_path, {"codex_enabled": True, "default_profile": "deep_debugging"}, session_key=SRC_UUID)
            with patch("codex_mcp.prefs._MAX_SESSION_OVERRIDES", 2):
                self.assertFalse(clone_session_override(prefs_path, source_key=SRC_UUID, target_key=DST_UUID))
            # Unrelated user session override must remain untouched; target skipped cleanly.
            self.assertTrue(read_prefs(prefs_path, session_key="sess-existing-001")["has_session_override"])
            self.assertFalse(read_prefs(prefs_path, session_key="sess-existing-001")["codex_enabled"])
            self.assertTrue(read_prefs(prefs_path, session_key=SRC_UUID)["has_session_override"])
            self.assertFalse(read_prefs(prefs_path, session_key=DST_UUID)["has_session_override"])


class AutoResumeModesAndServiceTests(unittest.TestCase):
    def _make_service(self, root: Path, *, brain_dir: Path | None = None, on_resumed=None):
        from codex_mcp.agy.accounts import NativeAccountsManager
        from codex_mcp.agy.credentials import SystemCredentialStore

        now_box = [1_800_000_000_000]
        host_email_box = [OLD]
        snap = {"hostPid": 100, "services": [{"pid": 20}]}
        cred = MagicMock(spec=SystemCredentialStore)
        cred.get_paths.return_value = {"desktopDbExists": False, "googleAccountsPath": root / "ga"}
        cred.read_active_credential.return_value = None
        cred.capture_snapshot.return_value = {}
        cred.apply_credential.return_value = {"ok": True}
        cred.restore_snapshot.return_value = {"ok": True}
        cred.is_unified_session_active.return_value = False
        manager = NativeAccountsManager(
            data_dir=root,
            credential_store=cred,
            disable_legacy_migration=True,
            connect_host_fn=MagicMock(),
            get_host_pid_fn=lambda: 100,
            now_ms_fn=lambda: now_box[0],
        )
        store = manager._load_store()
        for email, rem_5h in ((OLD, 0), (NEW, 80)):
            store["accounts"][email] = {
                "accountId": email,
                "accountScopeKey": email,
                "email": email,
                "hasRefreshToken": True,
                "credential": {"refreshToken": f"1//tok-{email}"},
                "lastQuotaUpdatedAtMs": now_box[0],
                "quotaSnapshot": {
                    "pools": [{
                        "poolKey": "shared_gemini_main",
                        "buckets": [
                            {"windowKey": "5h", "remainingPct": rem_5h, "resetAtMs": now_box[0] + 3600_000},
                            {"windowKey": "weekly", "remainingPct": 60, "resetAtMs": now_box[0] + 86400_000},
                        ],
                    }]
                },
            }
        store["activeAccountEmail"] = OLD
        manager._save_store(store)
        service = AgyService(
            data_dir=root,
            accounts_manager=manager,
            resolve_executable_fn=lambda: "antigravity",
            get_host_pid_fn=lambda _: 100,
            capture_services_fn=MagicMock(return_value=snap),
            reload_service_fn=MagicMock(return_value={"ok": True}),
            relaunch_fn=MagicMock(return_value={"ok": True}),
            now_ms_fn=lambda: now_box[0],
            on_conversation_resumed=on_resumed,
            brain_dir=brain_dir,
        )
        self.addCleanup(service.close)
        host_patch = patch("codex_mcp.agy.accounts.fetch_host_user_status", side_effect=lambda _: {"email": host_email_box[0]})
        host_patch.start()
        self.addCleanup(host_patch.stop)
        live_patch = patch("codex_mcp.agy.accounts.capture_supervised_language_servers", return_value=snap)
        live_patch.start()
        self.addCleanup(live_patch.stop)
        return service, manager, now_box, host_email_box

    def _attach_host(self, service: AgyService, now_box, host_email_box, *, source_id=SRC_UUID, fail_exact_400=False):
        creates: list[dict] = []

        def post(origin, path, body, csrf, timeout):
            if path.endswith("/GetUserStatus"):
                return {"userStatus": {"email": host_email_box[0]}}
            if path.endswith("/GetAllCascadeTrajectories"):
                return {"trajectorySummaries": {source_id: {"status": "ERROR", "lastModifiedMs": now_box[0], "model": "GEMINI_3_PRO"}}}
            if path.endswith("/GetCascadeTrajectorySteps"):
                return {"steps": [{"userInput": {"text": "fallback short"}}, {"timestamp": now_box[0], "errorMessage": {"error": "RESOURCE_EXHAUSTED"}}]}
            if path.endswith("/GetConversation"):
                return {"conversation": {"id": source_id, "title": "架构重构", "projectId": "proj", "environmentId": "env", "updateTime": "t1"}}
            if path.endswith("/CreateConversation"):
                creates.append(dict(body))
                if fail_exact_400 and body.get("model") == "gemini-4-neon-high":
                    raise RuntimeError('HTTP 400: {"code":"invalid_argument"}')
                return {"conversation": {"id": DST_UUID}}
            raise AssertionError(path)

        client = LocalHostClient("http://127.0.0.1:1", "tok", post_fn=post)
        service._connect_host = lambda: client
        service.manager._connect_host = lambda: client
        return creates

    def _finish_reload_report(self, root: Path, manager, now_box):
        last = manager.get_overview_state()["switchStatus"]["lastResult"]
        report_path = root / "launchers" / "last-reload-status.json"
        report_path.parent.mkdir(exist_ok=True)
        report_path.write_text(json.dumps({
            "txId": last["txId"],
            "outcome": "reloaded",
            "replacedAtMs": now_box[0],
            "newServicePids": [31],
        }), encoding="utf-8")

    def test_notify_in_place_sets_notified_without_creating_conversation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service, manager, now_box, host_email_box = self._make_service(root)
            creates = self._attach_host(service, now_box, host_email_box)
            with patch.object(service.auto_switch, "start"):
                res = service.set_auto_switch({"enabled": True, "autoResumeMode": "notify_in_place"})
            self.assertEqual(res["autoResumeMode"], "notify_in_place")
            self.assertFalse(res["autoResumeAfterSwitch"])
            self.assertEqual(res["autoSwitch"]["autoResumeMode"], "notify_in_place")

            service.auto_switch.evaluate_once()
            service.auto_switch.evaluate_once()
            host_email_box[0] = NEW
            self._finish_reload_report(root, manager, now_box)
            now_box[0] += 2500
            service.auto_switch.evaluate_once()

            self.assertEqual(len(creates), 0)
            ov = service.get_overview(include_auto_switch=True)
            self.assertEqual(ov["autoSwitch"]["lastAutoResume"], {
                "status": "notified",
                "sourceConversationId": SRC_UUID,
                "resumedConversationId": None,
                "targetEmail": NEW,
                "atMs": now_box[0],
                "reason": "notify_in_place",
            })

    def test_structured_handoff_dispatches_inline_packet_and_clones_session_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brain = root / "brain"
            prefs_path = root / "prefs.json"
            write_prefs(prefs_path, {"codex_enabled": True, "execution_engine": "pi"}, session_key=SRC_UUID)
            _write_transcript(brain, SRC_UUID, [
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\n实现结构化交接 /holistic-fix\n</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high", "tool_calls": [
                    {"name": "edit_file", "args": {"Path": json.dumps("codex_mcp/agy/handoff.py")}},
                ]},
            ])
            cloned_calls: list[tuple[str, str]] = []

            def on_resumed(src_id: str, dst_id: str):
                cloned_calls.append((src_id, dst_id))
                clone_session_override(prefs_path, source_key=src_id, target_key=dst_id)

            service, manager, now_box, host_email_box = self._make_service(root, brain_dir=brain, on_resumed=on_resumed)
            creates = self._attach_host(service, now_box, host_email_box, fail_exact_400=True)
            with patch.object(service.auto_switch, "start"):
                service.set_auto_switch({"enabled": True, "autoResumeMode": "structured_handoff"})
            service.auto_switch.evaluate_once()
            service.auto_switch.evaluate_once()
            host_email_box[0] = NEW
            self._finish_reload_report(root, manager, now_box)
            now_box[0] += 2500
            service.auto_switch.evaluate_once()

            self.assertEqual([c["model"] for c in creates], ["gemini-4-neon-high", "pro"])
            prompt = creates[0]["prompt"][0]["text"]
            self.assertIn("实现结构化交接 /holistic-fix", prompt)
            self.assertIn("## 流程门禁提醒", prompt)
            self.assertIn("codex_mcp/agy/handoff.py", prompt)
            self.assertEqual(cloned_calls, [(SRC_UUID, DST_UUID)])
            dst_prefs = read_prefs(prefs_path, session_key=DST_UUID)
            self.assertTrue(dst_prefs["has_session_override"])
            self.assertTrue(dst_prefs["codex_enabled"])
            self.assertEqual(dst_prefs["execution_engine"], "pi")

    def test_legacy_migration_and_fail_loud_conflict_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = AutoSwitchStore(root)
            (root / "switcher-config.json").write_text(json.dumps({"autoResumeAfterSwitch": False}), encoding="utf-8")
            cfg, err = store.load()
            self.assertFalse(err)
            self.assertEqual(cfg["autoResumeMode"], "off")
            self.assertFalse(cfg["autoResumeAfterSwitch"])

            (root / "switcher-config.json").write_text(json.dumps({"autoResumeAfterSwitch": True}), encoding="utf-8")
            cfg2, err2 = store.load()
            self.assertFalse(err2)
            self.assertEqual(cfg2["autoResumeMode"], "structured_handoff")
            self.assertTrue(cfg2["autoResumeAfterSwitch"])

        with self.assertRaises(ValueError):
            resolve_auto_resume_patch({"autoResumeMode": "notify_in_place", "autoResumeAfterSwitch": True})
        with self.assertRaises(ValueError):
            resolve_auto_resume_patch({"autoResumeMode": "structured_handoff", "autoResumeAfterSwitch": False})
        self.assertEqual(
            resolve_auto_resume_patch({"autoResumeMode": "notify_in_place", "autoResumeAfterSwitch": False}),
            "notify_in_place",
        )
        # MCP tool boundary also rejects conflicting dual fields fail-loud.
        with self.assertRaises(ValueError):
            agy_tools.call_tool(
                "agy-app-set-auto-switch",
                {"autoResumeMode": "notify_in_place", "autoResumeAfterSwitch": True},
                busy=False,
                bridge=None,
            )

    def test_mobile_panel_settings_accepts_mode_and_rejects_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service, _, _, _ = self._make_service(root)
            info = service.mobile_panel.ensure_started()
            base_url = info["url"].split("/?")[0]
            token = info["url"].split("token=")[1]

            def post_settings(payload: dict):
                req = urllib.request.Request(
                    f"{base_url}/api/settings",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-AGY-Token": token},
                    method="POST",
                )
                return urllib.request.urlopen(req, timeout=5)

            with post_settings({"autoResumeMode": "notify_in_place"}) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(resp.status, 200)
                self.assertEqual(data["autoResumeMode"], "notify_in_place")
                self.assertEqual(data["autoSwitch"]["autoResumeMode"], "notify_in_place")

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                post_settings({
                    "mobileRemoteGuardEnabled": True,
                    "autoResumeMode": "notify_in_place",
                    "autoResumeAfterSwitch": True,
                })
            self.assertEqual(ctx.exception.code, 400)
            # Atomic rejection: mobileRemoteGuardEnabled must NOT have been mutated before failing.
            self.assertFalse(service.get_overview(include_auto_switch=True)["mobileRemoteGuardEnabled"])

            # UI save-verification guard must reject bridge_unavailable / duplicate_owner as save failure.
            ui_src = Path("ui/src/agy-accounts.ts").read_text(encoding="utf-8")
            self.assertIn("bridge_unavailable", ui_src)
            self.assertIn("duplicate_owner", ui_src)
            self.assertIn("auto_switch_persistence_failed", ui_src)


if __name__ == "__main__":
    unittest.main()
