"""Unit tests for shared frontend progress & step formatting (`ui/src/progress-ui.ts`)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
PROGRESS_UI_SRC = UI_DIR / "src" / "progress-ui.ts"
I18N_SRC = UI_DIR / "src" / "i18n.ts"


_NODE_TEST_DRIVER = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

// Minimal DOM shim for i18n.ts
globalThis.window = { localStorage: { getItem: () => null, setItem: () => {} } };
globalThis.document = { documentElement: { lang: "zh-CN" } };

const uiDir = process.env.UI_DIR;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

async function loadBundle(entry) {
  const built = await esbuild.build({
    entryPoints: [entry],
    bundle: true,
    format: "esm",
    write: false,
    target: ["es2022"],
  });
  const code = built.outputFiles[0].text;
  return await import(`data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`);
}

const entryCode = `
export * from ${JSON.stringify(process.env.PROGRESS_UI_SRC)};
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

const {
  setLang,
  formatStepDisplay,
  formatDisplayPrompt,
  renderCallProgressBlock,
  renderCallStepsBlock,
  compactDisplaySteps,
  renderTaskRoleChip,
  computeProgressSignature,
  formatTokensWithScope,
  resolveHonestActionCount,
} = mod;

// 1. Structured step display in ZH and EN preserves original targets & metadata
setLang("zh");
const readDispZh = formatStepDisplay({
  ts: "2026-12-21T04:20:28+08:00",
  kind: "commandExecution",
  action: "read_file",
  status: "completed",
  target: "codex_mcp/prefs.py",
  label: "Read codex_mcp/prefs.py",
  duration_ms: 420,
});
assert.equal(readDispZh.verb, "读取");
assert.equal(readDispZh.target, "codex_mcp/prefs.py");
assert.equal(readDispZh.monoTarget, true);
assert.equal(readDispZh.durationText, "420ms");

setLang("en");
const readDispEn = formatStepDisplay({
  ts: "2026-12-21T04:20:28+08:00",
  kind: "commandExecution",
  action: "read_file",
  status: "completed",
  target: "codex_mcp/prefs.py",
  label: "Read codex_mcp/prefs.py",
});
assert.equal(readDispEn.verb, "Read");
assert.equal(readDispEn.target, "codex_mcp/prefs.py");

// 2. Legacy system template localization vs verbatim Codex text
setLang("zh");
const legacyCmd = formatStepDisplay({
  ts: "2026-12-21T04:20:17+08:00",
  kind: "commandExecution",
  label: "Completed command execution",
}, false);
assert.equal(legacyCmd.verb, "命令");
assert.equal(legacyCmd.target, "已完成");

const verbatimMsg = formatStepDisplay({
  ts: "2026-12-21T04:20:19+08:00",
  kind: "agentMessage",
  label: "Checked prefs.py and found 2 edge cases",
}, false);
assert.equal(verbatimMsg.target, "Checked prefs.py and found 2 edge cases");

// 3. Diff badge & exit code badge
const editDisp = formatStepDisplay({
  ts: "2026-12-21T04:20:20+08:00",
  kind: "fileChange",
  action: "edit_file",
  status: "completed",
  target: "codex_mcp/progress.py",
  files_count: 3,
  lines_added: 42,
  lines_removed: 7,
  label: "Edited codex_mcp/progress.py",
});
assert.equal(editDisp.verb, "修改");
assert.equal(editDisp.target, "codex_mcp/progress.py (+2)");
assert.equal(editDisp.diffBadge, "+42 -7");

const failDisp = formatStepDisplay({
  ts: "2026-12-21T04:20:22+08:00",
  kind: "commandExecution",
  action: "run_tests",
  status: "failed",
  target: "pytest tests/test_progress.py",
  exit_code: 2,
  label: "pytest failed",
});
assert.equal(failDisp.status, "failed");
assert.equal(failDisp.exitBadge, "exit 2");
assert.equal(failDisp.tone, "err");

// 4. Plan-driven real progress bar (never fake 11/12!)
const planHtml = renderCallProgressBlock({
  call_id: "c1",
  tool: "codex_run_task",
  status: "running",
  sandbox: "workspace-write",
  cwd: "/repo",
  prompt_preview: "Implement progress tracker",
  duration_ms: 0,
  plan_done: 3,
  plan_total: 5,
  plan_truncated: false,
  plan_explanation: "Working on tests now",
  plan: [
    { step: "Design progress tracker", status: "completed" },
    { step: "Implement parser", status: "completed" },
    { step: "Wire telemetry", status: "completed" },
    { step: "Add unit tests", status: "in_progress" },
    { step: "Run full suite", status: "pending" },
  ],
  activity_stats: {
    total_actions: 14, completed_actions: 13, failed_actions: 0,
    reads: 6, searches: 2, commands: 3, edits: 2, files_touched: 2,
    mcp_tools: 1, web_searches: 0, reasoning: 4,
  },
}, { isRunning: true, tone: "#2563eb", planExpanded: false });
assert.ok(planHtml.includes("3/5 · 60%"));
assert.ok(planHtml.includes("Add unit tests"));
assert.ok(planHtml.includes("Working on tests now"));
assert.ok(planHtml.includes("读 6"));
assert.ok(planHtml.includes("改 2 文件"));
assert.ok(planHtml.includes("data-toggle-plan-expand=\"c1\""));
assert.ok(!planHtml.includes("11/12"));

// 5. Non-plan progress: zero fake percentage, honest read-only stage rail (no editing stage)
const noPlanReviewHtml = renderCallProgressBlock({
  call_id: "c2",
  tool: "codex_review",
  status: "running",
  sandbox: "read-only",
  cwd: "/repo",
  prompt_preview: "[Review round 1/2 | software_engineering | code_diff] Check prefs",
  duration_ms: 0,
  current_stage: "exploring",
  stages_seen: ["exploring"],
  step_count: 19,
  activity_stats: {
    total_actions: 19, completed_actions: 18, failed_actions: 0,
    reads: 11, searches: 5, commands: 3, edits: 0, files_touched: 0,
    mcp_tools: 0, web_searches: 0, reasoning: 7,
  },
}, { isRunning: true, tone: "#2563eb", planExpanded: false });
assert.ok(!noPlanReviewHtml.includes("11/12"));
assert.ok(!noPlanReviewHtml.includes("92%"));
assert.ok(!noPlanReviewHtml.includes("编辑修改"));
assert.ok(noPlanReviewHtml.includes("检索分析"));
assert.ok(noPlanReviewHtml.includes("已执行 19 项"));

// 6. Review prompt prefix stripped ONLY for codex_review; full original in tooltip
const revPrompt = formatDisplayPrompt({
  tool: "codex_review",
  prompt_preview: "[Review round 1/2 | software_engineering | code_diff] 1. Check sparse overrides",
  cwd: "/repo",
});
assert.equal(revPrompt.text, "1. Check sparse overrides");
assert.equal(revPrompt.tooltip, "[Review round 1/2 | software_engineering | code_diff] 1. Check sparse overrides");

const askPrompt = formatDisplayPrompt({
  tool: "codex_ask",
  prompt_preview: "[Review round 1/2 | software_engineering | code_diff] literal text",
  cwd: "/repo",
});
assert.equal(askPrompt.text, "[Review round 1/2 | software_engineering | code_diff] literal text");

// 7. Task role chip & XSS escaping
assert.ok(renderTaskRoleChip({ tool: "codex_review", review_round: 2 }).includes("代码审查 R2"));
const stepsHtml = renderCallStepsBlock({
  call_id: "c3",
  steps: [
    { ts: "2026-12-21T04:20:28+08:00", kind: "commandExecution", action: "run_command", status: "in_progress", target: "<img onerror=alert(1)>", label: "x" },
  ],
}, { isRunning: true, tone: "#2563eb", defaultVisible: 6, expanded: false, allowToggle: true });
assert.ok(!stepsHtml.includes("<img onerror"));
assert.ok(stepsHtml.includes("&lt;img onerror=alert(1)&gt;"));

// 8. computeProgressSignature reacts to progress_revision and language changes
const sig1 = computeProgressSignature({ call_id: "c1", tool: "codex_ask", status: "running", sandbox: "read-only", cwd: "", prompt_preview: "", duration_ms: 0, progress_revision: 5 });
const sig2 = computeProgressSignature({ call_id: "c1", tool: "codex_ask", status: "running", sandbox: "read-only", cwd: "", prompt_preview: "", duration_ms: 0, progress_revision: 6 });
assert.notEqual(sig1, sig2);
setLang("en");
const sig3 = computeProgressSignature({ call_id: "c1", tool: "codex_ask", status: "running", sandbox: "read-only", cwd: "", prompt_preview: "", duration_ms: 0, progress_revision: 6 });
assert.notEqual(sig2, sig3);

// 9. Blocker 4: zero total_actions stays 0 (not replaced by step_count) & unobserved stages are NOT marked done
setLang("zh");
assert.equal(resolveHonestActionCount({
  step_count: 8,
  steps: [{ ts: "", kind: "reasoning", label: "x" }],
  activity_stats: {
    total_actions: 0, completed_actions: 0, failed_actions: 0,
    reads: 0, searches: 0, commands: 0, edits: 0, files_touched: 0,
    mcp_tools: 0, web_searches: 0, reasoning: 7,
  },
}), 0);
const zeroActHtml = renderCallProgressBlock({
  call_id: "c_zero",
  tool: "codex_run_task",
  status: "completed",
  sandbox: "workspace-write",
  cwd: "/repo",
  prompt_preview: "Direct answer",
  duration_ms: 500,
  step_count: 8,
  current_stage: "responding",
  stages_seen: ["preparing", "responding"],
  activity_stats: {
    total_actions: 0, completed_actions: 0, failed_actions: 0,
    reads: 0, searches: 0, commands: 0, edits: 0, files_touched: 0,
    mcp_tools: 0, web_searches: 0, reasoning: 7,
  },
}, { isRunning: false, tone: "#16a34a", planExpanded: false });
assert.ok(!zeroActHtml.includes("共 8 项"));
assert.ok(!zeroActHtml.includes('is-done"><span class="prog-stage-dot"></span><span>检索分析</span>'));
assert.ok(!zeroActHtml.includes('is-done"><span class="prog-stage-dot"></span><span>编辑修改</span>'));
assert.ok(zeroActHtml.includes('is-done"><span class="prog-stage-dot"></span><span>汇总输出</span>'));

// 10. Blocker 5: truncated plan uses proportional ratio bar (not 24 all-green segments) & honest toggle text
const truncPlan = Array.from({ length: 24 }, (_, i) => ({ step: `Step ${i + 1}`, status: "completed" }));
const truncHtml = renderCallProgressBlock({
  call_id: "c_trunc",
  tool: "codex_run_task",
  status: "running",
  sandbox: "workspace-write",
  cwd: "/repo",
  prompt_preview: "Large plan",
  duration_ms: 0,
  plan: truncPlan,
  plan_done: 24,
  plan_total: 48,
  plan_truncated: true,
}, { isRunning: true, tone: "#2563eb", planExpanded: false });
assert.ok(truncHtml.includes("24/48 · 50%"));
assert.ok(truncHtml.includes("prog-plan-bar-ratio-fill"));
assert.ok(truncHtml.includes("width:50%"));
assert.ok(truncHtml.includes("展开前 24 项（共 48 项）"));

// 11. Blocker 8: token_usage_scope clearly distinguishes last call & thread total in ZH/EN
assert.ok(formatTokensWithScope({ total_tokens: 1500 }, "last").includes("最近一次"));
assert.ok(formatTokensWithScope({ total_tokens: 1500 }, "thread").includes("线程累计"));
assert.ok(!formatTokensWithScope({ total_tokens: 1500 }, "turn").includes("("));

// 12. Legacy step deduplication & clear collapse/expand difference (3 collapsed vs all expanded)
const legacySteps = [
  { ts: "2026-12-21T05:17:17+08:00", kind: "reasoning", label: "Started reasoning" },
  { ts: "2026-12-21T05:17:17+08:00", kind: "reasoning", label: "Completed reasoning" },
  { ts: "2026-12-21T05:17:18+08:00", kind: "agentMessage", label: "Started agent message" },
  { ts: "2026-12-21T05:17:19+08:00", kind: "agentMessage", label: "Checked MCP profile rules" },
  { ts: "2026-12-21T05:17:19+08:00", kind: "reasoning", label: "Started reasoning" },
  { ts: "2026-12-21T05:17:22+08:00", kind: "reasoning", label: "Completed reasoning" },
  { ts: "2026-12-21T05:17:22+08:00", kind: "agentMessage", label: "Started agent message" },
  { ts: "2026-12-21T05:18:05+08:00", kind: "agentMessage", label: "Final verdict ready" },
];
const compacted = compactDisplaySteps(legacySteps, false);
assert.equal(compacted.length, 4);
const collapsedHtml = renderCallStepsBlock({ call_id: "c_leg", steps: legacySteps }, { isRunning: false, tone: "#16a34a", defaultVisible: 3, expanded: false, allowToggle: true });
const expandedHtml = renderCallStepsBlock({ call_id: "c_leg", steps: legacySteps }, { isRunning: false, tone: "#16a34a", defaultVisible: 3, expanded: true, allowToggle: true });
assert.equal((collapsedHtml.match(/class="prog-step-item /g) || []).length, 3);
assert.equal((expandedHtml.match(/class="prog-step-item /g) || []).length, 4);
assert.ok(collapsedHtml.includes("展开其余 1 条动态（共 4 条）"));
assert.ok(expandedHtml.includes("收起动态（仅看最近 3 条）"));
// Newest step renders at top in both collapsed and expanded views
assert.ok(collapsedHtml.indexOf("Final verdict ready") >= 0);
assert.ok(collapsedHtml.indexOf("Final verdict ready") < collapsedHtml.indexOf("Checked MCP profile rules"));
assert.ok(expandedHtml.indexOf("Final verdict ready") < expandedHtml.indexOf("Checked MCP profile rules"));
assert.ok(expandedHtml.indexOf("Checked MCP profile rules") > expandedHtml.indexOf("05:17:22"));

console.log("ALL_PROGRESS_UI_TESTS_OK");
"""


class TestUiProgress(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required for frontend unit tests")
    def test_progress_ui_behavior(self) -> None:
        env = {
            **os.environ,
            "UI_DIR": str(UI_DIR),
            "PROGRESS_UI_SRC": str(PROGRESS_UI_SRC),
            "I18N_SRC": str(I18N_SRC),
        }
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", _NODE_TEST_DRIVER],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("ALL_PROGRESS_UI_TESTS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
