"""Unit tests for Pi Agent engine selector & one-click setup UI components."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
ORCH_UI_SRC = UI_DIR / "src" / "orchestration-ui.ts"
SHARED_SRC = UI_DIR / "src" / "shared.ts"
CONTEXT_SYNC_SRC = UI_DIR / "src" / "context-sync.ts"
I18N_SRC = UI_DIR / "src" / "i18n.ts"


_NODE_TEST_DRIVER = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

globalThis.window = { localStorage: { getItem: () => null, setItem: () => {} } };
globalThis.document = { documentElement: { lang: "zh-CN" } };

const uiDir = process.env.UI_DIR;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

const entryCode = `
export { renderPiAgentDetailsPanel, renderCodexRuntimeDetailsPanel, renderOrchestrationCockpit, renderSidebarReadyCard, formatSessionContextText } from ${JSON.stringify(process.env.ORCH_UI_SRC)};
export { renderEngineBadge } from ${JSON.stringify(path.join(uiDir, "src", "engine-ui.ts"))};
export { normalizeSharedUserPrefs } from ${JSON.stringify(process.env.SHARED_SRC)};
export { captureConfigSyncSnapshot, needsConfigSyncNotice } from ${JSON.stringify(process.env.CONTEXT_SYNC_SRC)};
export { setLang } from ${JSON.stringify(process.env.I18N_SRC)};
`;
const built = await esbuild.build({
  stdin: { contents: entryCode, resolveDir: uiDir, loader: "ts" },
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const mod = await import(`data:text/javascript;base64,${Buffer.from(built.outputFiles[0].text, "utf8").toString("base64")}`);
const { renderPiAgentDetailsPanel, renderCodexRuntimeDetailsPanel, renderEngineBadge, renderOrchestrationCockpit, renderSidebarReadyCard, formatSessionContextText, normalizeSharedUserPrefs, captureConfigSyncSnapshot, needsConfigSyncNotice, setLang } = mod;

function makePiStatus(overrides = {}) {
  return {
    ok: true,
    action: "status",
    package_name: "@earendil-works/pi-coding-agent",
    pinned_version: "1.10.0",
    min_node_version: "22.19.0",
    execution_engine: "codex",
    installed: false,
    source: "none",
    version: null,
    cli_js: null,
    exe_path: null,
    runtime_dir: "C:\\Users\\alice\\.codex\\pi-runtime",
    node_exe: "node",
    node_version: "v24.14.0",
    node_ok: true,
    npm_exe: "npm",
    git_bash: "E:\\Git\\bin\\bash.exe",
    git_bash_ok: true,
    auth: {
      agent_dir: "C:\\Users\\alice\\.codex\\pi-agents\\default",
      auth_path: "C:\\Users\\alice\\.codex\\pi-agents\\default\\auth.json",
      pi_auth_synced: false,
      codex_auth_available: true,
      auth_ready: true,
      auth_source: "codex_bridge",
      provider: "openai-codex",
      email: "dev@example.com",
      account_id: "default",
    },
    ready: false,
    can_setup: true,
    can_remove_managed: false,
    warnings: [],
    ...overrides,
  };
}

// 1. Not installed (ZH): shows one-click setup button and not-installed status
setLang("zh");
const notInstalledHtml = renderPiAgentDetailsPanel({ data: makePiStatus() });
assert.ok(notInstalledHtml.includes("一键配置并启用 Pi Agent"));
assert.ok(notInstalledHtml.includes('data-pi-action="setup_and_use"'));
assert.ok(notInstalledHtml.includes("v24.14.0"));
assert.ok(notInstalledHtml.includes("dev@example.com"));

// 2. Ready managed state: shows sync_auth, reinstall, remove_managed, and Pi badge
const readyData = makePiStatus({
  installed: true,
  source: "managed",
  version: "1.10.0",
  ready: true,
  can_remove_managed: true,
  auth: { ...makePiStatus().auth, pi_auth_synced: true },
});
const readyHtml = renderPiAgentDetailsPanel({ data: readyData });
assert.ok(readyHtml.includes("v1.10.0"));
assert.ok(readyHtml.includes("插件托管"));
assert.ok(readyHtml.includes('data-pi-action="sync_auth"'));
assert.ok(readyHtml.includes('data-pi-action="remove_managed"'));
assert.ok(!readyHtml.includes('data-pi-action="setup_and_use"'));
assert.ok(renderEngineBadge("pi").includes("Pi"));
assert.ok(renderEngineBadge("pi").includes('data-agent-icon="pi"'));
assert.equal(renderEngineBadge("codex"), "");

// 3. Cockpit integration: renders Codex Native vs Pi Agent switcher
const basePrefs = {
  codex_enabled: true,
  execution_engine: "pi",
  default_profile: "software_engineering",
  collaboration_intensity: "standard",
  default_autonomy: "autopilot",
  quota_elasticity: { enabled: false, mode: "balanced" },
  profile_model_overrides: {},
  mode: "auto",
  manual_model: "gpt-6.3-astra",
  manual_reasoning_effort: "high",
  auto_primary_model: "gpt-6.3-astra",
  auto_review_model: "",
  auto_effort_by_stage: { plan: "high", execute: "high", review: "xhigh" },
  block_high_cost_models: false,
  orchestration_note: "",
  reset_credit_policy: { allow_model_auto_use: false, min_5h_remaining_percent: 10, min_weekly_remaining_percent: 20, max_hours_to_weekly_reset: 24, min_reset_credits_reserve: 0, scenarios: [] },
};
const cockpitHtml = renderOrchestrationCockpit({
  scope: "sidebar",
  prefs: basePrefs,
  savedPrefs: basePrefs,
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high", "xhigh", "max"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: false, exhausted: false, profiles: false, pi: false },
  piAgent: readyData,
});
assert.ok(cockpitHtml.includes("执行智能体引擎"));
assert.ok(cockpitHtml.includes('data-set-engine="codex"'));
assert.ok(cockpitHtml.includes('data-set-engine="pi"'));
assert.ok(cockpitHtml.includes("Pi v1.10.0 · 已就绪"));

// 3a. Before Pi/Codex status finishes loading (piAgent: null), must show Checking... and NEVER flash Not Set Up / Quick Setup
const uncheckedPiHtml = renderOrchestrationCockpit({
  scope: "sidebar",
  prefs: basePrefs,
  savedPrefs: basePrefs,
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high", "xhigh", "max"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: false, exhausted: false, profiles: false, pi: false },
  piAgent: null,
  piAgentLoading: false,
});
assert.ok(uncheckedPiHtml.includes("检测中…"));
assert.ok(!uncheckedPiHtml.includes("Pi 未配置"));
assert.ok(!uncheckedPiHtml.includes('data-pi-action="setup_and_use"'));

// 3b. Sidebar Ready card stays focused on status/records only — must NOT render "+ 加画像" button
const readyCardHtml = renderSidebarReadyCard({
  codexEnabled: true,
  quotaUnavailable: false,
  prefs: basePrefs,
  quota: null,
  domainProfiles: [],
});
assert.ok(readyCardHtml.includes("Pi"));
assert.ok(!readyCardHtml.includes("data-prof-open-creator"));
assert.ok(!readyCardHtml.includes("加画像"));

// 4. Context sync detects execution_engine change + normalizeSharedUserPrefs preserves execution_engine
const normalized = normalizeSharedUserPrefs({ codex_enabled: true, execution_engine: "pi" }, basePrefs);
assert.equal(normalized.execution_engine, "pi");
const baseSnap = captureConfigSyncSnapshot({ codex_enabled: true, execution_engine: "codex" });
assert.equal(needsConfigSyncNotice(baseSnap, { codex_enabled: true, execution_engine: "codex" }), false);
assert.equal(needsConfigSyncNotice(baseSnap, { codex_enabled: true, execution_engine: "pi" }), true);

// 5. Codex runtime panel: ready, missing binary, missing auth (+ open accounts button), auto-expand
setLang("zh");
const codexReady = {
  installed: true,
  codex_exe: "C:\\Program Files\\WindowsApps\\OpenAI.Codex_26.1215.5372.0_x64__2p2nqsd0c76g0\\app\\resources\\codex.exe",
  version: "0.179.0-alpha.5.1",
  auth_ready: true,
  auth_mode: "chatgpt_official",
  email: "dev@example.com",
  plan_type: "plus",
  account_id: "default",
  codex_home: "C:\\Users\\alice\\.codex",
  ready: true,
  error: null,
};
const codexReadyPanel = renderCodexRuntimeDetailsPanel({ data: codexReady });
assert.ok(codexReadyPanel.includes("0.179.0-alpha.5.1"));
assert.ok(codexReadyPanel.includes("dev@example.com · PLUS"));
assert.ok(codexReadyPanel.includes('class="btn btn-subtle" data-codex-runtime-action="open_accounts"'));

const codexMissingPanel = renderCodexRuntimeDetailsPanel({
  data: {
    ...codexReady,
    installed: false,
    codex_exe: null,
    version: null,
    ready: false,
    source: "none",
    can_setup: true,
    can_remove_managed: false,
    install_command: "npm install -g @openai/codex",
    error: "not found",
  },
});
assert.ok(codexMissingPanel.includes("未检测到官方 Codex"));
assert.ok(codexMissingPanel.includes('data-codex-runtime-action="install"'));
assert.ok(codexMissingPanel.includes('data-codex-runtime-action="copy_install"'));
assert.ok(codexMissingPanel.includes("一键安装 Codex CLI"));

const codexMissingNoNpmPanel = renderCodexRuntimeDetailsPanel({
  data: {
    ...codexReady,
    installed: false,
    codex_exe: null,
    version: null,
    ready: false,
    source: "none",
    can_setup: false,
    error: "not found",
  },
});
assert.ok(codexMissingNoNpmPanel.includes("未检测到 npm"));

const codexManagedPanel = renderCodexRuntimeDetailsPanel({
  data: { ...codexReady, source: "managed", can_remove_managed: true },
});
assert.ok(codexManagedPanel.includes("插件托管"));
assert.ok(codexManagedPanel.includes('data-codex-runtime-action="remove_managed"'));

const codexNoAuthPanel = renderCodexRuntimeDetailsPanel({
  data: { ...codexReady, auth_ready: false, auth_mode: "missing", email: null, plan_type: null, ready: false },
});
assert.ok(codexNoAuthPanel.includes('class="btn btn-primary" data-codex-runtime-action="open_accounts"'));
assert.ok(codexNoAuthPanel.includes("导入 / 管理 Codex 凭证"));

const codexMissingSidebarHtml = renderOrchestrationCockpit({
  scope: "sidebar",
  prefs: { ...basePrefs, execution_engine: "codex" },
  savedPrefs: { ...basePrefs, execution_engine: "codex" },
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high", "xhigh", "max"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: false, exhausted: false, profiles: false, pi: false },
  piAgent: {
    ...readyData,
    codex_runtime: {
      ...codexReady,
      installed: false,
      codex_exe: null,
      version: null,
      ready: false,
      source: "none",
      can_setup: true,
    },
  },
});
assert.ok(codexMissingSidebarHtml.includes('data-codex-runtime-action="install"'));
assert.ok(codexMissingSidebarHtml.includes('data-codex-runtime-action="copy_install"'));
// Independent error state: piAgentError never leaks into Sidebar Codex install strip
const codexIsolatedErrHtml = renderOrchestrationCockpit({
  scope: "sidebar",
  prefs: { ...basePrefs, execution_engine: "codex" },
  savedPrefs: { ...basePrefs, execution_engine: "codex" },
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high", "xhigh", "max"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: false, exhausted: false, profiles: false, pi: false },
  piAgentError: "PI_ONLY_ERROR_MUST_NOT_LEAK",
  codexInstallError: null,
  piAgent: {
    ...readyData,
    codex_runtime: {
      ...codexReady,
      installed: false,
      codex_exe: null,
      version: null,
      ready: false,
      source: "none",
      can_setup: true,
    },
  },
});
assert.ok(!codexIsolatedErrHtml.includes("PI_ONLY_ERROR_MUST_NOT_LEAK"));

const codexCockpitHtml = renderOrchestrationCockpit({
  scope: "sidebar",
  prefs: { ...basePrefs, execution_engine: "codex" },
  savedPrefs: { ...basePrefs, execution_engine: "codex" },
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high", "xhigh", "max"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: false, exhausted: false, profiles: false, pi: false },
  piAgent: { ...readyData, codex_runtime: { ...codexReady, auth_ready: false, auth_mode: "missing", ready: false } },
});
assert.ok(codexCockpitHtml.includes("Codex 未登录"));
assert.ok(codexCockpitHtml.includes('data-agent-open-creator="sidebar"'));
assert.ok(!codexCockpitHtml.includes("data-open-agents-page"));
assert.ok(!codexCockpitHtml.includes('data-codex-runtime-action="open_accounts"'));
assert.ok(!codexCockpitHtml.includes('data-pi-action="setup_and_use"'));

// 6. English locale + XSS escaping
setLang("en");
const enHtml = renderPiAgentDetailsPanel({ data: makePiStatus({ git_bash: "C:\\<img src=x>\\bash.exe" }) });
assert.ok(enHtml.includes("One-Click Setup &amp; Enable Pi"));
assert.ok(!enHtml.includes("<img src=x>"));
assert.ok(enHtml.includes("&lt;img src=x&gt;"));
const enCodexHtml = renderCodexRuntimeDetailsPanel({
  data: { ...codexReady, codex_exe: "C:\\<script>alert(1)</script>\\codex.exe" },
});
assert.ok(!enCodexHtml.includes("<script>"));
assert.ok(enCodexHtml.includes("&lt;script&gt;"));

// 7. User-friendly session context pill formatting (ZH & EN) preserves machine session_key/codex_enabled contract
setLang("zh");
const zhCtx = formatSessionContextText({
  key: "3fcb64aa-1829-4c2c-b0bf-a3554fce58ea",
  prefs: { ...basePrefs, has_session_override: true, collaboration_intensity: "strict", quota_exhausted_behavior: "ask_user" },
});
assert.ok(zhCtx.includes("协同状态：已开启 · 本对话配置"));
assert.ok(zhCtx.includes("执行引擎：Pi Agent"));
assert.ok(zhCtx.includes("严苛双审 · 全速自动"));
assert.ok(zhCtx.includes("三阶段模型：gpt-6.3-astra（设计 high → 开发 high → 验收 xhigh）"));
assert.ok(zhCtx.includes("AGY 推荐：Gemini Neon (High)"));
assert.ok(zhCtx.includes("[Codex Session Config | session_key=3fcb64aa-1829-4c2c-b0bf-a3554fce58ea | codex_enabled=true]"));
assert.ok(!zhCtx.includes("Always pass session_key="));
assert.ok(!zhCtx.includes("collaboration_intensity="));

const zhDisabledCtx = formatSessionContextText({
  key: "3fcb64aa-1829-4c2c-b0bf-a3554fce58ea",
  prefs: { ...basePrefs, codex_enabled: false, has_session_override: true },
  includeDisableAck: true,
});
assert.ok(zhDisabledCtx.includes("协同状态：已关闭 · 本对话配置"));
assert.ok(zhDisabledCtx.includes("codex_enabled=false"));
assert.ok(zhDisabledCtx.includes("agy-codex-open-status"));

setLang("en");
const enCtx = formatSessionContextText({
  key: "conv-temp1234",
  prefs: { ...basePrefs, has_session_override: true },
});
assert.ok(enCtx.includes("Status: Enabled · This Chat"));
assert.ok(enCtx.includes("adopt_session_key=\"conv-temp1234\""));
assert.ok(enCtx.includes("[Codex Session Config | session_key=conv-temp1234 | codex_enabled=true]"));

console.log("UI_PI_AGENT_TESTS_OK");
"""


class TestUiPiAgent(unittest.TestCase):
    def test_codex_runtime_status_never_leaks_tokens(self) -> None:
        import base64
        import json
        import tempfile
        from unittest.mock import patch
        from codex_mcp.client import CodexAppServerClient

        def _fake_jwt(payload: dict[str, object]) -> str:
            enc = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
            return f"e30.{enc}.sig"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_exe = root / "OpenAI.Codex_26.1215.5372.0_x64" / "codex.exe"
            fake_exe.parent.mkdir(parents=True)
            fake_exe.write_bytes(b"")
            auth_file = root / "auth.json"
            secret_access = _fake_jwt({"email": "user@example.com", "exp": 4102444800})
            secret_id = _fake_jwt({"email": "user@example.com", "https://api.openai.com/auth": {"chatgpt_plan_type": "plus"}})
            auth_file.write_text(
                json.dumps({"tokens": {"access_token": secret_access, "refresh_token": "SECRET_REFRESH", "id_token": secret_id}}),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"CODEX_TELEMETRY_FILE": str(root / "tel.jsonl")}):
                client = CodexAppServerClient(codex_exe=str(fake_exe))
            try:
                rt = client.get_codex_runtime_status(account_id="default", codex_home=root)
                self.assertTrue(rt["installed"])
                self.assertTrue(rt["auth_ready"])
                self.assertTrue(rt["ready"])
                self.assertEqual(rt["auth_mode"], "chatgpt_official")
                self.assertEqual(rt["email"], "user@example.com")
                self.assertEqual(rt["plan_type"], "plus")
                self.assertEqual(rt["version"], "26.1215.5372.0")
                dumped = json.dumps(rt)
                self.assertNotIn("SECRET_REFRESH", dumped)
                self.assertNotIn(secret_access, dumped)

                # Missing binary
                with patch("codex_mcp.client.find_codex_exe", side_effect=FileNotFoundError("no codex")):
                    client._resolved_exe = None
                    client._explicit_exe = None
                    rt_missing = client.get_codex_runtime_status(account_id="default", codex_home=root)
                self.assertFalse(rt_missing["installed"])
                self.assertFalse(rt_missing["ready"])

                # Missing auth
                auth_file.unlink()
                client._explicit_exe = str(fake_exe)
                rt_noauth = client.get_codex_runtime_status(account_id="default", codex_home=root)
                self.assertTrue(rt_noauth["installed"])
                self.assertFalse(rt_noauth["auth_ready"])
                self.assertFalse(rt_noauth["ready"])

                # api_key in auth.json without CODEX_ALLOW_API_KEY
                auth_file.write_text(json.dumps({"OPENAI_API_KEY": "sk-SECRET-KEY"}), encoding="utf-8")
                with patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "0"}):
                    rt_api_off = client.get_codex_runtime_status(account_id="default", codex_home=root)
                self.assertEqual(rt_api_off["auth_mode"], "api_key")
                self.assertFalse(rt_api_off["auth_ready"])
                self.assertNotIn("sk-SECRET-KEY", json.dumps(rt_api_off))

                # manage_pi_agent("status") embeds codex_runtime
                with (
                    patch.object(client, "get_prefs", return_value={"execution_engine": "codex", "codex_accounts": []}),
                    patch.object(client, "_active_account_snapshot", return_value=("default", root)),
                    patch("codex_mcp.client.get_pi_status", return_value={"ok": True, "ready": False}),
                ):
                    combined = client.manage_pi_agent(action="status")
                self.assertIn("codex_runtime", combined)
                self.assertFalse(combined["codex_runtime"]["ready"])
            finally:
                client.shutdown()

    def test_pi_agent_ui_and_context_sync(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not available")
        env = dict(os.environ)
        env["UI_DIR"] = str(UI_DIR)
        env["ORCH_UI_SRC"] = str(ORCH_UI_SRC)
        env["SHARED_SRC"] = str(SHARED_SRC)
        env["CONTEXT_SYNC_SRC"] = str(CONTEXT_SYNC_SRC)
        env["I18N_SRC"] = str(I18N_SRC)
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", _NODE_TEST_DRIVER],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("UI_PI_AGENT_TESTS_OK", proc.stdout)

    def test_sidebar_prefetches_runtime_status_without_session_gen_drop(self) -> None:
        src = (UI_DIR / "src" / "sidebar.ts").read_text(encoding="utf-8")
        fn_start = src.index("async function fetchSidebarPiAgentStatus()")
        fn_end = src.index("async function runSidebarPiAgentAction(", fn_start)
        fn_body = src[fn_start:fn_end]
        self.assertNotIn("bindingGeneration", fn_body)
        boot_idx = src.index("fetchPrefs()")
        boot_tail = src[boot_idx:]
        self.assertIn("void fetchSidebarPiAgentStatus();", boot_tail)
        self.assertIn("void fetchSidebarGlobalRules();", boot_tail)


if __name__ == "__main__":
    unittest.main()
