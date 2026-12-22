"""Unit tests for the Anti-Defensive Coding global rules UI component (`ui/src/orchestration-ui.ts`)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
ORCH_UI_SRC = UI_DIR / "src" / "orchestration-ui.ts"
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
export { renderAntiDefensiveRulesAccordion, formatGlobalRulesActionToast } from ${JSON.stringify(process.env.ORCH_UI_SRC)};
export { setLang, getLang } from ${JSON.stringify(process.env.I18N_SRC)};
`;
const built = await esbuild.build({
  stdin: { contents: entryCode, resolveDir: uiDir, loader: "ts" },
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const mod = await import(`data:text/javascript;base64,${Buffer.from(built.outputFiles[0].text, "utf8").toString("base64")}`);
const { renderAntiDefensiveRulesAccordion, formatGlobalRulesActionToast, setLang } = mod;

function makePayload(overrides = {}) {
  return {
    ok: true,
    action: "status",
    scope: "all",
    outcome: "ok",
    rule_id: "anti-defensive",
    rule_version: "v1",
    rule_title_zh: "反过度防御与精简实现（Anti-Defensive Coding）",
    rule_title_en: "Anti-Defensive Coding & Minimal Implementation",
    rule_points_zh: ["边界校验", "快速失败", "直接替换", "复杂度成比例", "交付前自检"],
    rule_points_en: ["Validate at boundaries", "Fail fast", "Delete don't wrap", "Proportional", "Self-check"],
    rule_markdown: "## ...",
    budget_bytes: 32768,
    summary_status: "missing",
    counts: {
      total: 1,
      managed_current: 0,
      managed_outdated: 0,
      manual_present: 0,
      missing: 1,
      conflict: 0,
      skipped: 0,
      error: 0,
      changed: 0,
    },
    can_apply: true,
    can_adopt_manual: false,
    can_remove: false,
    targets: [
      {
        path: "C:\\Users\\alice\\.codex\\AGENTS.md",
        codex_home: "C:\\Users\\alice\\.codex",
        is_default_home: true,
        account_ids: ["default"],
        account_labels: ["Default (~/.codex)"],
        exists: false,
        status: "missing",
        changed: false,
        size_bytes: 0,
        over_budget: false,
        managed_version: null,
        manual_equivalent: false,
        override_file_present: false,
        warnings: [],
        error: null,
      },
    ],
    message: "",
    ...overrides,
  };
}

// 1. Missing state (ZH): header has direct apply button, no remove button
setLang("zh");
const missingHtml = renderAntiDefensiveRulesAccordion({ data: makePayload(), open: false });
assert.ok(missingHtml.includes("Codex 降防御规则"));
assert.ok(missingHtml.includes("未补充"));
assert.ok(missingHtml.includes('data-global-rules-action="apply"'));
assert.ok(missingHtml.includes("一键补充"));
assert.ok(!missingHtml.includes('data-global-rules-action="remove"'));

// 2. Applied state: green badge, no write button in header, remove button with exact count in details
const appliedData = makePayload({
  summary_status: "applied",
  counts: { total: 1, managed_current: 1, managed_outdated: 0, manual_present: 0, missing: 0, conflict: 0, skipped: 0, error: 0, changed: 0 },
  can_apply: false,
  can_remove: true,
  targets: [{ ...makePayload().targets[0], exists: true, status: "managed_current", size_bytes: 2048, managed_version: "v1" }],
});
const appliedClosed = renderAntiDefensiveRulesAccordion({ data: appliedData, open: false });
assert.ok(appliedClosed.includes("已生效"));
assert.ok(!appliedClosed.includes('data-global-rules-action="apply"'));
assert.ok(!appliedClosed.includes('data-global-rules-action="adopt_manual"'));
const appliedOpen = renderAntiDefensiveRulesAccordion({ data: appliedData, open: true });
assert.ok(appliedOpen.includes("移除托管规则 (1)"));
assert.ok(appliedOpen.includes("2.0 KB"));
assert.ok(appliedOpen.includes("边界校验"));

// 3. Manual custom state: does NOT show apply, shows explicit adopt_manual with custom warning
const manualCustomData = makePayload({
  summary_status: "manual",
  counts: { total: 1, managed_current: 0, managed_outdated: 0, manual_present: 1, missing: 0, conflict: 0, skipped: 0, error: 0, changed: 0 },
  can_apply: false,
  can_adopt_manual: true,
  targets: [{ ...makePayload().targets[0], exists: true, status: "manual_present", manual_equivalent: false, size_bytes: 1800 }],
});
const manualOpen = renderAntiDefensiveRulesAccordion({ data: manualCustomData, open: true });
assert.ok(manualOpen.includes("手写规则"));
assert.ok(manualOpen.includes("替换为托管"));
assert.ok(manualOpen.includes('data-global-rules-action="adopt_manual"'));
assert.ok(manualOpen.includes("不会重复写入"));
assert.ok(!manualOpen.includes('data-global-rules-action="apply"'));
assert.ok(manualOpen.includes("与标准模板存在差异"));

// 3b. Manual equivalent state: shows plain-language adopt hint explaining rule is already active
const manualEqData = makePayload({
  summary_status: "manual",
  counts: { total: 1, managed_current: 0, managed_outdated: 0, manual_present: 1, missing: 0, conflict: 0, skipped: 0, error: 0, changed: 0 },
  can_apply: false,
  can_adopt_manual: true,
  targets: [{ ...makePayload().targets[0], exists: true, status: "manual_present", manual_equivalent: true, size_bytes: 1800 }],
});
const manualEqOpen = renderAntiDefensiveRulesAccordion({ data: manualEqData, open: true });
assert.ok(manualEqOpen.includes("转为托管"));
assert.ok(manualEqOpen.includes("当前已正常生效"));
assert.ok(!manualEqOpen.includes("与标准模板存在差异"));

// 4. Mixed partial state + warnings + XSS escaping + busy disabling
const mixedData = makePayload({
  summary_status: "partial",
  counts: { total: 2, managed_current: 0, managed_outdated: 0, manual_present: 1, missing: 1, conflict: 0, skipped: 0, error: 0, changed: 0 },
  can_apply: true,
  can_adopt_manual: true,
  targets: [
    {
      ...makePayload().targets[0],
      path: "C:\\Users\\<img src=x onerror=alert(1)>\\.codex\\AGENTS.md",
      exists: true,
      status: "manual_present",
      manual_equivalent: true,
      warnings: ["override_shadowing", "over_32kib_budget"],
      size_bytes: 40000,
    },
    {
      ...makePayload().targets[0],
      path: "C:\\Users\\alice\\.codex-acc2\\AGENTS.md",
      status: "missing",
      warnings: ["missing_custom_home"],
    },
  ],
});
const mixedOpen = renderAntiDefensiveRulesAccordion({ data: mixedData, busy: true, open: true });
assert.ok(mixedOpen.includes("部分生效 1/2"));
assert.ok(mixedOpen.includes("处理中…"));
assert.ok(mixedOpen.includes("AGENTS.override.md"));
assert.ok(mixedOpen.includes("32 KiB"));
assert.ok(!mixedOpen.includes("<img src=x"));
assert.ok(mixedOpen.includes("&lt;img src=x"));

// 5. Conflict state: blocks writes, displays conflict notice
const conflictData = makePayload({
  summary_status: "conflict",
  counts: { total: 1, managed_current: 0, managed_outdated: 0, manual_present: 0, missing: 0, conflict: 1, skipped: 0, error: 0, changed: 0 },
  can_apply: false,
  can_adopt_manual: false,
  can_remove: false,
  targets: [{ ...makePayload().targets[0], exists: true, status: "conflict", error: "Duplicate markers" }],
});
const conflictOpen = renderAntiDefensiveRulesAccordion({ data: conflictData, open: true });
assert.ok(conflictOpen.includes("标记异常"));
assert.ok(conflictOpen.includes("禁止自动写入"));
assert.ok(conflictOpen.includes("Duplicate markers"));
assert.ok(!conflictOpen.includes('data-global-rules-action="apply"'));

// 6. Toast formatting + English locale
const tApplied = formatGlobalRulesActionToast("apply", makePayload({ outcome: "ok", counts: { ...makePayload().counts, changed: 2 } }));
assert.equal(tApplied.isError, false);
assert.ok(tApplied.text.includes("2"));

const tFailed = formatGlobalRulesActionToast("apply", makePayload({ ok: false, outcome: "failed", message: "EACCES" }));
assert.equal(tFailed.isError, true);
assert.ok(tFailed.text.includes("EACCES"));

setLang("en");
const enHtml = renderAntiDefensiveRulesAccordion({ data: makePayload(), open: true });
assert.ok(enHtml.includes("Codex Anti-Defensive Rules"));
assert.ok(enHtml.includes("Apply Rules"));
assert.ok(enHtml.includes("Validate at boundaries"));

console.log("UI_GLOBAL_RULES_TESTS_OK");
"""


class TestUiGlobalRules(unittest.TestCase):
    def test_global_rules_accordion_and_toasts(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not available")
        env = dict(os.environ)
        env["UI_DIR"] = str(UI_DIR)
        env["ORCH_UI_SRC"] = str(ORCH_UI_SRC)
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
        self.assertIn("UI_GLOBAL_RULES_TESTS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
