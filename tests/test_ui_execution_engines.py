"""Unit tests for multi-engine selector, external details panel, and custom CLI agent creator UI."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
ICONS_SRC = UI_DIR / "src" / "icons.ts"
ENGINE_UI_SRC = UI_DIR / "src" / "engine-ui.ts"
AGENTS_UI_SRC = UI_DIR / "src" / "agents-ui.ts"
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
export { renderAgentIcon } from ${JSON.stringify(process.env.ICONS_SRC)};
export {
  applyCustomEnginePreset,
  createEmptyCustomEngineDraft,
  customEngineDraftFromSummary,
  draftToCustomEnginePayload,
  formatArgListInput,
  parseArgListInput,
  parseEnvNamesInput,
  parseModelListInput,
  renderCustomEngineCreatorPanel,
  renderEngineBadge,
  renderEngineChip,
  renderEngineSelectorGrid,
} from ${JSON.stringify(process.env.ENGINE_UI_SRC)};
export {
  createEmptyAgentsImportState,
  createEmptyAgentsModelDraft,
  createEmptyAgentsQuickAddState,
  getDraftCandidateModels,
  getEffectiveDraftSelectedModels,
  modelDraftFromEngine,
  renderAgentsHubPage,
} from ${JSON.stringify(process.env.AGENTS_UI_SRC)};
export { renderOrchestrationCockpit, renderSidebarReadyCard, formatSessionContextText } from ${JSON.stringify(process.env.ORCH_UI_SRC)};
export { isAnyStageCodexPool, isIndependentEngine, normalizeExecutionEngine, normalizeSharedUserPrefs, normalizeSidebarEngineVisibility, normalizeStageBindings } from ${JSON.stringify(process.env.SHARED_SRC)};
export { AGENT_CREATOR_SLASH_COMMAND, captureConfigSyncSnapshot, composeModelContextBlocks, needsConfigSyncNotice } from ${JSON.stringify(process.env.CONTEXT_SYNC_SRC)};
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

const {
  renderAgentIcon,
  applyCustomEnginePreset,
  createEmptyCustomEngineDraft,
  customEngineDraftFromSummary,
  draftToCustomEnginePayload,
  formatArgListInput,
  parseArgListInput,
  parseEnvNamesInput,
  parseModelListInput,
  renderCustomEngineCreatorPanel,
  renderEngineBadge,
  renderEngineChip,
  renderEngineSelectorGrid,
  createEmptyAgentsImportState,
  createEmptyAgentsModelDraft,
  createEmptyAgentsQuickAddState,
  getDraftCandidateModels,
  getEffectiveDraftSelectedModels,
  modelDraftFromEngine,
  renderAgentsHubPage,
  renderOrchestrationCockpit,
  renderSidebarReadyCard,
  formatSessionContextText,
  isAnyStageCodexPool,
  isIndependentEngine,
  normalizeExecutionEngine,
  normalizeSharedUserPrefs,
  normalizeSidebarEngineVisibility,
  normalizeStageBindings,
  AGENT_CREATOR_SLASH_COMMAND,
  captureConfigSyncSnapshot,
  composeModelContextBlocks,
  needsConfigSyncNotice,
  setLang,
} = mod;

// 1. Engine normalization & policy checks
assert.equal(normalizeExecutionEngine("claude-code"), "claude-code");
assert.equal(normalizeExecutionEngine("gemini-cli"), "gemini-cli");
assert.equal(normalizeExecutionEngine("opencode"), "opencode");
assert.equal(normalizeExecutionEngine("custom_aider"), "custom_aider");
assert.equal(normalizeExecutionEngine("INVALID SPACE!"), "codex");
assert.equal(isIndependentEngine("codex"), false);
assert.equal(isIndependentEngine("pi"), false);
assert.equal(isIndependentEngine("claude-code"), true);
assert.equal(isIndependentEngine("custom_aider"), true);

// 2. Context sync detects external engine & stage_bindings switches
const snap1 = captureConfigSyncSnapshot({ codex_enabled: true, execution_engine: "codex" });
assert.equal(needsConfigSyncNotice(snap1, { codex_enabled: true, execution_engine: "claude-code" }), true);
const snap2 = captureConfigSyncSnapshot({ codex_enabled: true, execution_engine: "claude-code" });
assert.equal(needsConfigSyncNotice(snap2, { codex_enabled: true, execution_engine: "claude-code" }), false);
assert.equal(needsConfigSyncNotice(snap2, { codex_enabled: true, execution_engine: "custom_aider" }), true);
assert.equal(
  needsConfigSyncNotice(snap2, {
    codex_enabled: true,
    execution_engine: "claude-code",
    stage_bindings: { plan: { engine_id: "claude-code", model: "opus" } },
  }),
  true,
);
assert.deepEqual(
  normalizeStageBindings({
    plan: { engine_id: "Claude-Code", model: " opus ", reasoning_effort: "HIGH" },
    execute: { engine_id: "codex" },
    review: {},
  }),
  {
    plan: { engine_id: "claude-code", model: "opus", reasoning_effort: "high" },
    execute: { engine_id: "codex" },
  },
);

// 3. Arg & env parsers
assert.deepEqual(parseArgListInput('--message "hello world" --yes'), ["--message", "hello world", "--yes"]);
assert.deepEqual(parseArgListInput('["run", "--format", "json"]'), ["run", "--format", "json"]);
assert.deepEqual(parseEnvNamesInput("ANTHROPIC_API_KEY, BAD-KEY, OPENAI_BASE_URL; 123BAD"), [
  "ANTHROPIC_API_KEY",
  "OPENAI_BASE_URL",
]);

// 4. Presets & payload validation (aider preset does not hardcode colliding id)
setLang("zh");
const empty = createEmptyCustomEngineDraft(7);
assert.equal(empty.baseRevision, 7);
assert.ok(draftToCustomEnginePayload(empty).error);
const aiderDraft = applyCustomEnginePreset("aider", empty);
const { payload, error } = draftToCustomEnginePayload(aiderDraft);
assert.equal(error, undefined);
assert.equal(payload.id, undefined);
assert.equal(payload.executable, "aider");
assert.equal(payload.prompt_transport, "stdin");
assert.equal(payload.supports_readonly, true);
assert.deepEqual(payload.readonly_args, ["--chat-mode", "ask"]);

// 4b. Lossless round-trip editing preserves spaced/empty args, disabled flag, empty template/version_args, effort_flag, models, and baseRevision
const spacedArgs = ["-p", "", "C:\\Program Files\\test agent.py", "--flag", "value with spaces"];
assert.deepEqual(parseArgListInput(formatArgListInput(spacedArgs)), spacedArgs);
const richCustom = {
  id: "custom_rich",
  name: "Rich Agent",
  builtin: false,
  kind: "custom",
  account_policy: "independent",
  enabled: false,
  installed: true,
  ready: false,
  version: "1.0",
  executable: "python",
  capabilities: { streaming: true, resume: true, tools: true, read_only: true, workspace_write: true, model_selection: true, reasoning_effort: true },
  warnings: [],
  revision: 4,
  custom_config: {
    id: "custom_rich",
    name: "Rich Agent",
    description: "desc",
    enabled: false,
    executable: "python",
    args: spacedArgs,
    readonly_args: ["--mode", "read only"],
    write_args: ["--mode", "write all"],
    prompt_transport: "stdin",
    prompt_arg_template: "",
    output_format: "jsonl",
    model_flag: "--model",
    default_model: "local-m1",
    models: ["local-m1", "local-m2"],
    effort_flag: "--effort",
    resume_flag: "--resume",
    version_args: [],
    env_names: ["MY_KEY"],
    timeout_sec: 420,
    supports_readonly: true,
    supports_workspace_write: true,
  },
};
const richDraft = customEngineDraftFromSummary(richCustom, 9);
assert.equal(richDraft.baseRevision, 9);
richDraft.name = "Rich Agent Renamed";
const { payload: richSaved, error: richErr } = draftToCustomEnginePayload(richDraft);
assert.equal(richErr, undefined);
assert.equal(richSaved.enabled, false);
assert.deepEqual(richSaved.args, spacedArgs);
assert.deepEqual(richSaved.readonly_args, ["--mode", "read only"]);
assert.deepEqual(richSaved.write_args, ["--mode", "write all"]);
assert.equal(richSaved.prompt_arg_template, "");
assert.equal(richSaved.effort_flag, "--effort");
assert.deepEqual(richSaved.models, ["local-m1", "local-m2"]);
assert.deepEqual(richSaved.version_args, []);

// 5. Cockpit renders built-ins + custom engine + external details + XSS escaping
const engines = [
  {
    id: "codex",
    name: "Codex Native",
    name_zh: "Codex 原生",
    builtin: true,
    kind: "codex",
    account_policy: "codex_pool",
    enabled: true,
    installed: true,
    ready: true,
    version: "0.179.0",
    executable: "codex.exe",
    capabilities: { streaming: true, resume: true, tools: true, read_only: true, workspace_write: true, model_selection: true, reasoning_effort: true },
    warnings: [],
  },
  {
    id: "pi",
    name: "Pi Agent",
    name_zh: "Pi Agent",
    builtin: true,
    kind: "pi",
    account_policy: "codex_pool",
    enabled: true,
    installed: true,
    ready: true,
    version: "1.10.0",
    executable: "pi",
    capabilities: { streaming: true, resume: true, tools: true, read_only: true, workspace_write: true, model_selection: true, reasoning_effort: true },
    warnings: [],
  },
  {
    id: "claude-code",
    name: "Claude Code",
    name_zh: "Claude Code",
    builtin: true,
    kind: "claude-code",
    account_policy: "independent",
    enabled: true,
    installed: true,
    ready: true,
    version: "2.1.348",
    executable: "C:\\npm\\claude.ps1",
    models: ["opus", "sonnet", "haiku"],
    supported_efforts: ["low", "medium", "high", "xhigh", "max"],
    capabilities: { streaming: true, resume: true, tools: true, read_only: true, workspace_write: true, model_selection: true, reasoning_effort: true },
    warnings: [],
  },
  {
    id: "custom_xss",
    name: "My <script>Agent</script>",
    builtin: false,
    kind: "custom",
    account_policy: "independent",
    enabled: true,
    installed: true,
    ready: true,
    version: "1.0.0",
    executable: "C:\\<img src=x>\\agent.exe",
    capabilities: { streaming: false, resume: false, tools: true, read_only: false, workspace_write: true, model_selection: false, reasoning_effort: false },
    warnings: [],
    custom_config: {
      id: "custom_xss",
      name: "My <script>Agent</script>",
      executable: "C:\\<img src=x>\\agent.exe",
      args: ["run"],
      prompt_transport: "stdin",
      output_format: "text",
      supports_readonly: false,
      supports_workspace_write: true,
    },
  },
];

const basePrefs = {
  codex_enabled: true,
  execution_engine: "claude-code",
  default_profile: "software_engineering",
  collaboration_intensity: "standard",
  default_autonomy: "checkpoint",
  quota_elasticity: { enabled: false, mode: "balanced" },
  profile_model_overrides: {},
  mode: "auto",
  manual_model: "gpt-6.3-astra",
  manual_reasoning_effort: "high",
  auto_primary_model: "gpt-6.3-astra",
  auto_review_model: "",
  auto_effort_by_stage: { plan: "high", execute: "high", review: "high" },
  block_high_cost_models: false,
  orchestration_note: "",
  reset_credit_policy: { allow_model_auto_use: false, min_5h_remaining_percent: 10, min_weekly_remaining_percent: 20, max_hours_to_weekly_reset: 24, min_reset_credits_reserve: 0, scenarios: [] },
};

const normPrefs = normalizeSharedUserPrefs({ codex_enabled: true, execution_engine: "claude-code" }, basePrefs);
assert.equal(normPrefs.execution_engine, "claude-code");

const cockpitHtml = renderOrchestrationCockpit({
  scope: "sidebar",
  prefs: {
    ...basePrefs,
    stage_bindings: {
      plan: { engine_id: "claude-code", model: "opus", reasoning_effort: "high" },
      execute: { engine_id: "codex", model: "gpt-6.3-astra", reasoning_effort: "high" },
      review: { engine_id: "custom_xss" },
    },
  },
  savedPrefs: basePrefs,
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: true, exhausted: false, profiles: false, pi: true },
  engines,
  customEngineDraft: { ...aiderDraft, open: true },
});
// Orchestration cockpit in Sidebar is strictly selection-only + lightweight /codex-agent capsule
assert.ok(cockpitHtml.includes('data-set-engine="claude-code"'));
assert.ok(cockpitHtml.includes('data-set-engine="custom_xss"'));
assert.ok(cockpitHtml.includes('data-agent-open-creator="sidebar"'));
assert.ok(!cockpitHtml.includes("data-open-agents-page"));
assert.ok(!cockpitHtml.includes("data-engine-open-creator"));
assert.ok(!cockpitHtml.includes("data-engine-creator-save"));
assert.ok(cockpitHtml.includes('data-stage-engine="plan"'));
assert.ok(cockpitHtml.includes('data-stage-model="plan"'));
assert.ok(cockpitHtml.includes('data-stage-effort="plan"'));
assert.ok(cockpitHtml.includes('data-stage-engine="execute"'));
assert.ok(cockpitHtml.includes('data-stage-engine="review"'));
assert.ok(cockpitHtml.includes("data-stage-bindings-reset"));
assert.ok(cockpitHtml.includes("Claude Code v2.1.348"));
assert.ok(cockpitHtml.includes("不支持指定模型"));
assert.ok(!cockpitHtml.includes("<script>Agent</script>"));
assert.ok(cockpitHtml.includes("&lt;script&gt;Agent&lt;/script&gt;"));

// Sidebar engine visibility filtering: hides unselected engines while preserving active hidden engine with tag
const filteredSidebarHtml = renderOrchestrationCockpit({
  scope: "sidebar",
  prefs: {
    ...basePrefs,
    execution_engine: "claude-code",
    sidebar_engine_visibility: { mode: "selected", ids: ["codex"] },
    stage_bindings: { execute: { engine_id: "custom_xss" } },
  },
  savedPrefs: basePrefs,
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: true, exhausted: false, profiles: false, pi: false },
  engines,
  agentCreatorAttached: true,
});
assert.ok(filteredSidebarHtml.includes('data-set-engine="codex"'));
assert.ok(filteredSidebarHtml.includes('data-set-engine="claude-code"')); // active hidden engine preserved
assert.ok(filteredSidebarHtml.includes("已隐藏"));
assert.ok(!filteredSidebarHtml.includes('data-set-engine="pi"'));
assert.ok(filteredSidebarHtml.includes('aria-pressed="true"'));
assert.ok(filteredSidebarHtml.includes("✓ /codex-agent"));

// Dashboard orchestration cockpit keeps the Manage Agents link
const dashCockpitHtml = renderOrchestrationCockpit({
  scope: "dashboard",
  prefs: basePrefs,
  savedPrefs: basePrefs,
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: false, exhausted: false, profiles: false },
  engines,
});
assert.ok(dashCockpitHtml.includes("data-open-agents-page"));
assert.ok(!dashCockpitHtml.includes('data-agent-open-creator="sidebar"'));

// Agent creator capsule composes cleanly in context-sync
const composedAgentCapsule = composeModelContextBlocks({
  systemDecision: { kind: "empty" },
  systemBlock: null,
  profileCreatorDraft: null,
  currentSessionKey: "sess-1234",
  profileCreatorBlock: null,
  agentCreatorDraft: { sessionKey: "sess-1234" },
  agentCreatorBlock: { label: AGENT_CREATOR_SLASH_COMMAND, text: "/codex-agent prompt" },
});
assert.equal(composedAgentCapsule.kind, "sync");
assert.equal(composedAgentCapsule.blocks.length, 1);
assert.equal(composedAgentCapsule.blocks[0]._meta["com.google.antigravity/ui"].label, "/codex-agent");

// Mixed-stage codex_pool detection
assert.equal(isAnyStageCodexPool({ execution_engine: "claude-code", stage_bindings: {} }, engines), false);
assert.equal(
  isAnyStageCodexPool({ execution_engine: "claude-code", stage_bindings: { execute: { engine_id: "codex" } } }, engines),
  true,
);

// 5b. Dedicated Dashboard Agents Hub page renders visibility toggles, quick-add capsule, checklist models, and import preview
const claudeWithDiscovery = {
  ...engines[2],
  discovered_models: ["opencode-zen/deepseek-v4.1-flash-free"],
  preset_models: ["opus", "sonnet", "haiku"],
  configured_models: ["custom/my-claude"],
  model_selection_mode: "selected",
  selected_models: ["opencode-zen/deepseek-v4.1-flash-free", "custom/my-claude"],
  models: ["opencode-zen/deepseek-v4.1-flash-free", "custom/my-claude"],
};
const draftClaude = modelDraftFromEngine(claudeWithDiscovery, 12);
assert.equal(draftClaude.baseRevision, 12);
assert.deepEqual(getEffectiveDraftSelectedModels(draftClaude), ["opencode-zen/deepseek-v4.1-flash-free", "custom/my-claude"]);
assert.ok(getDraftCandidateModels(draftClaude).includes("opus"));
// 120-model cap preserved without silent 64-model truncation
const models120 = Array.from({ length: 120 }, (_, i) => `m-${i + 1}`);
assert.equal(parseModelListInput(models120.join("\n")).length, 120);
// Unchecked model does NOT reappear in stage model dropdown when model_selection_mode === "selected",
// AND renders an explicit stale-binding warning + one-click reset button
const strictStageHtml = renderOrchestrationCockpit({
  scope: "dashboard",
  prefs: {
    ...basePrefs,
    stage_bindings: { plan: { engine_id: "claude-code", model: "opus" } },
  },
  savedPrefs: basePrefs,
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: true, exhausted: false, profiles: false },
  engines: [engines[0], engines[1], claudeWithDiscovery, engines[3]],
});
assert.ok(!strictStageHtml.includes('value="opus"'));
assert.ok(strictStageHtml.includes('value="opencode-zen/deepseek-v4.1-flash-free"'));
assert.ok(strictStageHtml.includes('data-stage-model-clear="plan"'));
assert.ok(strictStageHtml.includes("取消识别"));

// Day-1 Agents Hub: single exclusive sheet (AI tab), interactive model cards + star default + collapsed env accordion
const agentsHubAiHtml = renderAgentsHubPage({
  scope: "dashboard",
  idPrefix: "d",
  engines: [engines[0], engines[1], claudeWithDiscovery, engines[3]],
  activeEngineId: "codex",
  selectedEngineId: "claude-code",
  filter: "all",
  panelMode: "add_ai",
  envAccordionOpen: false,
  statusKnown: true,
  sidebarVisibility: normalizeSidebarEngineVisibility({ mode: "selected", ids: ["codex", "claude-code"] }),
  codexModelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  piAgent: null,
  piAgentLoading: false,
  piAgentBusy: false,
  piAgentError: null,
  globalRules: null,
  globalRulesLoading: false,
  globalRulesBusy: false,
  globalRulesError: null,
  engineTesting: false,
  engineTestResult: {
    ok: true,
    action: "engine_test",
    engine_id: "claude-code",
    mode: "smoke_prompt",
    duration_ms: 142,
    tested_model: "opus",
    confirmed_model: "claude-opus-4-6",
    output_preview: "OK",
  },
  testModelDraft: "opus",
  modelDraft: { ...draftClaude, saveError: "conflict" },
  quickAddState: { ...createEmptyAgentsQuickAddState(), open: true, desc: "aider" },
  customEngineDraft: createEmptyCustomEngineDraft(),
  importState: createEmptyAgentsImportState(),
  renderCodexRuntimeDetails: () => "<div>codex-rt</div>",
  renderPiDetails: () => "<div>pi-rt</div>",
});
assert.ok(agentsHubAiHtml.includes('data-agents-panel-open="add_ai"'));
assert.ok(!agentsHubAiHtml.includes('data-agents-panel-open="add_manual"')); // manual add tab removed
assert.ok(agentsHubAiHtml.includes("data-agents-quick-scan"));
assert.ok(agentsHubAiHtml.includes('data-agent-quick-chip="aider"'));
assert.ok(agentsHubAiHtml.includes("data-agents-quick-launch"));
assert.ok(agentsHubAiHtml.includes('data-agent-set-default="claude-code"'));
assert.ok(agentsHubAiHtml.includes('data-agent-sidebar-toggle="claude-code"'));
assert.ok(agentsHubAiHtml.includes("data-agents-vis-all"));
assert.ok(agentsHubAiHtml.includes("data-agents-vis-ready"));
assert.ok(agentsHubAiHtml.includes('data-agent-model-toggle="opencode-zen/deepseek-v4.1-flash-free"'));
assert.ok(agentsHubAiHtml.includes('data-agent-model-default="opencode-zen/deepseek-v4.1-flash-free"'));
assert.ok(agentsHubAiHtml.includes("data-agent-models-auto-toggle"));
assert.ok(agentsHubAiHtml.includes('data-agent-save-models="claude-code"')); // retry bar visible on saveError
assert.ok(agentsHubAiHtml.includes('id="d-agent-test-model"'));
assert.ok(agentsHubAiHtml.includes("claude-opus-4-6"));
assert.ok(agentsHubAiHtml.includes("data-agents-env-toggle"));
assert.ok(!agentsHubAiHtml.includes("data-engine-creator-save")); // mutually exclusive: manual form not rendered in add_ai
assert.ok(!agentsHubAiHtml.includes("data-agents-import-preview")); // mutually exclusive: import not rendered in add_ai
assert.ok(!agentsHubAiHtml.includes("<script>Agent</script>"));

// Day-1 Agents Hub: manual tab + import/export tab + expanded env accordion + search filter
const agentsHubManualHtml = renderAgentsHubPage({
  scope: "dashboard",
  idPrefix: "d",
  engines: [engines[0], engines[1], claudeWithDiscovery, engines[3]],
  activeEngineId: "claude-code",
  selectedEngineId: "custom_xss",
  filter: "all",
  panelMode: "add_manual",
  envAccordionOpen: true,
  statusKnown: true,
  sidebarVisibility: normalizeSidebarEngineVisibility({ mode: "all", ids: [] }),
  codexModelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  piAgent: null,
  piAgentLoading: false,
  piAgentBusy: false,
  piAgentError: null,
  globalRules: null,
  globalRulesLoading: false,
  globalRulesBusy: false,
  globalRulesError: null,
  engineTesting: false,
  engineTestResult: null,
  testModelDraft: "",
  modelDraft: { ...modelDraftFromEngine(engines[3]), searchQuery: "nope" },
  quickAddState: createEmptyAgentsQuickAddState(),
  customEngineDraft: customEngineDraftFromSummary(engines[3], 9),
  importState: createEmptyAgentsImportState(),
  renderCodexRuntimeDetails: () => "<div>codex-rt</div>",
  renderPiDetails: () => "<div>pi-rt</div>",
});
assert.ok(agentsHubManualHtml.includes("data-engine-creator-save"));
assert.ok(agentsHubManualHtml.includes('data-engine-edit="custom_xss"'));
assert.ok(agentsHubManualHtml.includes('data-engine-delete="custom_xss"'));
assert.ok(agentsHubManualHtml.includes('id="d-agent-model-search"'));
assert.ok(!agentsHubManualHtml.includes("<img src=x>"));

const agentsHubImportHtml = renderAgentsHubPage({
  scope: "dashboard",
  idPrefix: "d",
  engines: [engines[0], engines[1], claudeWithDiscovery, engines[3]],
  activeEngineId: "claude-code",
  selectedEngineId: "claude-code",
  filter: "ready",
  panelMode: "import_export",
  envAccordionOpen: false,
  statusKnown: true,
  sidebarVisibility: normalizeSidebarEngineVisibility({ mode: "all", ids: [] }),
  codexModelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  piAgent: null,
  piAgentLoading: false,
  piAgentBusy: false,
  piAgentError: null,
  globalRules: null,
  globalRulesLoading: false,
  globalRulesBusy: false,
  globalRulesError: null,
  engineTesting: false,
  engineTestResult: null,
  testModelDraft: "",
  modelDraft: draftClaude,
  quickAddState: createEmptyAgentsQuickAddState(),
  customEngineDraft: createEmptyCustomEngineDraft(),
  importState: {
    ...createEmptyAgentsImportState(),
    open: true,
    jsonText: '{"schema_version":1,"custom_engines":[]}',
    preview: { to_create: ["custom_demo"], to_overwrite: [], to_skip: [], builtin_overrides: ["claude-code"], warnings: [] },
  },
  renderCodexRuntimeDetails: () => "<div>codex-rt</div>",
  renderPiDetails: () => "<div>pi-rt</div>",
});
assert.ok(agentsHubImportHtml.includes("data-agents-import-preview"));
assert.ok(agentsHubImportHtml.includes("data-agents-import-apply"));
assert.ok(agentsHubImportHtml.includes("custom_demo"));

// 7. Edit draft round-trip & creator panel rendering (embedded & standalone)
const editDraft = customEngineDraftFromSummary(engines[3]);
const editHtml = renderCustomEngineCreatorPanel({ idPrefix: "d", draft: editDraft });
assert.ok(editHtml.includes("编辑自定义智能体"));
assert.ok(editHtml.includes("disabled")); // id input locked on edit
const embeddedHtml = renderCustomEngineCreatorPanel({ idPrefix: "d", draft: editDraft, embedded: true });
assert.ok(embeddedHtml.includes("engine-creator-embedded"));
assert.ok(!embeddedHtml.includes("engine-creator-panel"));

// 8. Quota-unavailable hints stay non-blocking on Sidebar Ready Card, and independent engines omit Codex no-quota badge
const readyCardCodexOff = renderSidebarReadyCard({
  codexEnabled: false,
  quotaUnavailable: true,
  prefs: { ...basePrefs, codex_enabled: false, execution_engine: "codex" },
  engines,
});
assert.ok(!readyCardCodexOff.includes('id="sb-quick-enable-codex" disabled'));
assert.ok(readyCardCodexOff.includes("Codex 无可用额度"));

const readyCardOff = renderSidebarReadyCard({
  codexEnabled: false,
  quotaUnavailable: true,
  prefs: { ...basePrefs, codex_enabled: false, execution_engine: "claude-code" },
  engines,
});
assert.ok(!readyCardOff.includes('id="sb-quick-enable-codex" disabled'));
assert.ok(!readyCardOff.includes("Codex 无可用额度"));

const readyCardOn = renderSidebarReadyCard({
  codexEnabled: true,
  quotaUnavailable: true,
  prefs: basePrefs,
  engines,
});
assert.ok(readyCardOn.includes("Claude"));
assert.ok(readyCardOn.includes("独立认证"));
assert.ok(!readyCardOn.includes("6.3-astra"));
assert.ok(!readyCardOn.includes("Codex 无可用额度"));

assert.ok(renderEngineBadge("claude-code", engines).includes("Claude"));
assert.equal(renderEngineBadge("codex", engines), "");

const ctxZh = formatSessionContextText({
  key: "3fcb64aa-1829-4c2c-b0bf-a3554fce58ea",
  prefs: { ...basePrefs, mode: "manual", manual_model: "gpt-6.2-sol", quota_exhausted_behavior: "wait_for_reset", has_session_override: true },
  engines,
  guardLine: "\nquota_guard=paused(5h_remaining=0%<=5%; resume_wait_sec=960)",
  decisionLines: [
    "quota_decision(id=qd1; rev=1; source=codex; state=waiting_reset; choice=wait_for_reset) | User already chose wait_for_reset (do NOT ask again or fall back locally).",
    "quota_decision(id=qd2; rev=1; source=agy; state=pending) | AGY alert.",
  ],
});
assert.ok(ctxZh.includes("执行引擎：Claude Code"));
assert.ok(ctxZh.includes("独立引擎模型"));
assert.ok(!ctxZh.includes("gpt-6.2-sol"));
assert.ok(!ctxZh.includes("gpt-6.3-astra"));
assert.ok(!ctxZh.includes("quota_guard=paused"));
assert.ok(!ctxZh.includes("source=codex"));
assert.ok(!ctxZh.includes("wait_for_reset"));
assert.ok(ctxZh.includes("source=agy"));

setLang("en");
const hubEn = renderAgentsHubPage({
  scope: "dashboard",
  idPrefix: "d",
  engines: [engines[0], engines[1], claudeWithDiscovery, engines[3]],
  activeEngineId: "codex",
  selectedEngineId: "claude-code",
  filter: "all",
  panelMode: "none",
  envAccordionOpen: false,
  statusKnown: true,
  sidebarVisibility: normalizeSidebarEngineVisibility({ mode: "all", ids: [] }),
  codexModelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  piAgent: null,
  piAgentLoading: false,
  piAgentBusy: false,
  piAgentError: null,
  globalRules: null,
  globalRulesLoading: false,
  globalRulesBusy: false,
  globalRulesError: null,
  engineTesting: false,
  engineTestResult: null,
  testModelDraft: "",
  modelDraft: draftClaude,
  quickAddState: createEmptyAgentsQuickAddState(),
  customEngineDraft: createEmptyCustomEngineDraft(),
  importState: createEmptyAgentsImportState(),
  renderCodexRuntimeDetails: () => "<div>codex-rt</div>",
  renderPiDetails: () => "<div>pi-rt</div>",
});
assert.ok(hubEn.includes("Test Connection"));
assert.ok(hubEn.includes("Set as Default"));

// 9. Codex & Pi custom API models: optgroup grouping, per-stage dynamic badge, all-3-stages custom API, and 120 removable chips
setLang("zh");
const manyCustomModels = Array.from({ length: 120 }, (_, idx) => `custom/model-${idx + 1}`);
const codexWithCustom = {
  ...engines[0],
  pool_models: ["gpt-6.3-astra", "gpt-6.2-sol"],
  custom_models: manyCustomModels,
  configured_models: manyCustomModels,
  custom_providers: [{ id: "custom", name: "Custom Proxy", base_url: "http://127.0.0.1:3425/v1", wire_api: "responses" }],
  models: ["gpt-6.3-astra", "gpt-6.2-sol", ...manyCustomModels],
};
const piWithCustom = {
  ...engines[1],
  pool_models: ["gpt-6.3-astra"],
  custom_models: ["anthropic/claude-sonnet-4-6", "ollama/qwen2.5-coder:7b"],
  configured_models: ["ollama/qwen2.5-coder:7b"],
  custom_providers: [
    { id: "anthropic", name: "anthropic", base_url: "", wire_api: "auth" },
    { id: "ollama", name: "ollama", base_url: "http://127.0.0.1:11434/v1", wire_api: "openai-completions" },
  ],
  models: ["gpt-6.3-astra", "anthropic/claude-sonnet-4-6", "ollama/qwen2.5-coder:7b"],
};
const customEngines = [codexWithCustom, piWithCustom, engines[2], engines[3]];

// 9a. Cockpit stage selector groups pool vs custom API models and updates stage badge dynamically
const mixedStagePrefs = {
  ...basePrefs,
  execution_engine: "pi",
  stage_bindings: {
    plan: { engine_id: "codex", model: "custom/model-1", reasoning_effort: "high" },
    execute: { engine_id: "pi", model: "anthropic/claude-sonnet-4-6", reasoning_effort: "high" },
    review: { engine_id: "pi", model: "gpt-6.3-astra", reasoning_effort: "xhigh" },
  },
};
assert.equal(isAnyStageCodexPool(mixedStagePrefs, customEngines), true);
const cockpitMixed = renderOrchestrationCockpit({
  scope: "dashboard",
  prefs: mixedStagePrefs,
  savedPrefs: mixedStagePrefs,
  engines: customEngines,
  domainProfiles: [],
  snapshot: null,
  accordions: { model: true, exhausted: false, profiles: false, pi: true },
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high", "xhigh"],
});
assert.ok(cockpitMixed.includes('<optgroup label="Codex 账号池">'));
assert.ok(cockpitMixed.includes('<optgroup label="自定义 API / 已接入模型">'));
assert.ok(cockpitMixed.includes("custom/model-1"));
assert.ok(cockpitMixed.includes("anthropic/claude-sonnet-4-6"));
// Verify each stage card's own auth badge independently (not just optgroup labels)
const stageBlocks = cockpitMixed.split('<div class="ts-stage-card').slice(1);
assert.equal(stageBlocks.length, 3);
assert.ok(stageBlocks[0].includes('class="pill pill-ok"') && stageBlocks[0].includes('>自定义 API</span>'));
assert.ok(!stageBlocks[0].includes('>Codex 账号池</span>'));
assert.ok(stageBlocks[1].includes('class="pill pill-ok"') && stageBlocks[1].includes('>自定义 API</span>'));
assert.ok(!stageBlocks[1].includes('>Codex 账号池</span>'));
assert.ok(stageBlocks[2].includes('class="pill pill-info"') && stageBlocks[2].includes('>Codex 账号池</span>'));
assert.ok(!stageBlocks[2].includes('>自定义 API</span>'));

// 9b. All 3 stages switched to custom API models suppresses Codex no-quota badge
const allCustomPrefs = {
  ...basePrefs,
  execution_engine: "pi",
  stage_bindings: {
    plan: { engine_id: "codex", model: "custom/model-1", reasoning_effort: "high" },
    execute: { engine_id: "pi", model: "anthropic/claude-sonnet-4-6", reasoning_effort: "high" },
    review: { engine_id: "codex", model: "custom/model-60", reasoning_effort: "high" },
  },
};
assert.equal(isAnyStageCodexPool(allCustomPrefs, customEngines), false);
const readyAllCustom = renderSidebarReadyCard({
  codexEnabled: true,
  quotaUnavailable: true,
  prefs: allCustomPrefs,
  engines: customEngines,
});
assert.ok(!readyAllCustom.includes("Codex 无可用额度"));

// 9c. Agents Hub renders Codex & Pi custom API controls and keeps the 60th manual model removable (no 48-chip truncation)
for (const targetEngineId of ["codex", "pi"]) {
  const hubCustom = renderAgentsHubPage({
    scope: "dashboard",
    idPrefix: "d",
    engines: customEngines,
    activeEngineId: targetEngineId,
    selectedEngineId: targetEngineId,
    filter: "all",
    panelMode: "none",
    envAccordionOpen: false,
    statusKnown: true,
    sidebarVisibility: normalizeSidebarEngineVisibility({ mode: "all", ids: [] }),
    codexModelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
    piAgent: null,
    piAgentLoading: false,
    piAgentBusy: false,
    piAgentError: null,
    globalRules: null,
    globalRulesLoading: false,
    globalRulesBusy: false,
    globalRulesError: null,
    engineTesting: false,
    engineTestResult: null,
    testModelDraft: "",
    modelDraft: createEmptyAgentsModelDraft(),
    quickAddState: createEmptyAgentsQuickAddState(),
    customEngineDraft: createEmptyCustomEngineDraft(),
    importState: createEmptyAgentsImportState(),
    renderCodexRuntimeDetails: () => "<div>codex-rt</div>",
    renderPiDetails: () => "<div>pi-rt</div>",
  });
  assert.ok(hubCustom.includes(`data-agent-discover-models="${targetEngineId}"`));
  assert.ok(hubCustom.includes(`data-agent-custom-model-add="${targetEngineId}"`));
  if (targetEngineId === "codex") {
    assert.ok(hubCustom.includes('title="http://127.0.0.1:3425/v1"'));
    assert.ok(hubCustom.includes('data-agent-custom-model-remove="codex|custom/model-120"'));
    const removeMatches = hubCustom.match(/data-agent-custom-model-remove="codex\|/g) || [];
    assert.equal(removeMatches.length, 120);
    assert.ok(hubCustom.includes("is-scrollable"));
  } else {
    assert.ok(hubCustom.includes('data-agent-custom-model-remove="pi|ollama/qwen2.5-coder:7b"'));
    assert.ok(hubCustom.includes("anthropic/claude-sonnet-4-6"));
  }
  assert.ok(hubCustom.includes(`agent-icon is-md`) && hubCustom.includes(`agent-icon is-lg`));
  assert.ok(!hubCustom.includes("engine-dot"));
}

// Unified size-adaptive agent icon primitive & count-aware engine selector grid
for (const [eid, tone] of [
  ["codex", "is-tone-codex"],
  ["pi", "is-tone-pi"],
  ["claude-code", "is-tone-claude"],
  ["gemini-cli", "is-tone-gemini"],
  ["opencode", "is-tone-opencode"],
]) {
  const sm = renderAgentIcon(eid, { size: "sm", framed: true, status: "ready" });
  assert.ok(sm.includes(`data-agent-icon="${eid}"`));
  assert.ok(sm.includes("agent-icon is-sm"));
  assert.ok(sm.includes(tone));
  assert.ok(sm.includes("is-framed"));
  assert.ok(sm.includes("agent-icon-status is-ready"));
}
const gemA = renderAgentIcon("gemini-cli", { size: "sm" });
const gemB = renderAgentIcon("gemini-cli", { size: "sm" });
assert.notEqual(gemA, gemB, "gemini gradient IDs must be unique per render");
assert.ok(renderAgentIcon("pi", { size: "sm" }).includes("#EE826C") && renderAgentIcon("pi", { size: "sm" }).includes("#4B9CE2") && renderAgentIcon("pi", { size: "sm" }).includes("#F2B84B"));
assert.ok(renderAgentIcon("claude-code", { size: "sm" }).includes("#D97757"));
const customIcon = renderAgentIcon('my-"cli"', { size: "lg", framed: true, status: "missing", label: "<Aider>" });
assert.ok(customIcon.includes("is-tone-custom"));
assert.ok(customIcon.includes("is-lg"));
assert.ok(customIcon.includes("agent-icon-status is-missing"));
assert.ok(customIcon.includes('data-agent-icon="my-&quot;cli&quot;"'));
assert.ok(customIcon.includes(">A<"));
assert.ok(!customIcon.includes("<Aider>"));
assert.ok(!customIcon.includes("<defs"));

const protoIcon = renderAgentIcon("constructor", { size: "md", status: "disabled" });
assert.ok(protoIcon.includes("is-tone-custom"));
assert.ok(protoIcon.includes("agent-icon-status is-disabled"));
assert.ok(protoIcon.includes(">C<"));

const unknownStatusIcon = renderAgentIcon("codex", { size: "xs", status: "unknown" });
assert.ok(!unknownStatusIcon.includes("agent-icon-status"));
assert.ok(!unknownStatusIcon.includes("<defs") && !unknownStatusIcon.includes(" id="));

const grid1 = renderEngineSelectorGrid({
  dataPrefix: "set",
  selectedEngine: "codex",
  engines: engines.slice(0, 1),
  statusKnown: true,
});
assert.ok(grid1.includes("engine-grid is-cols-1"));
assert.ok(grid1.includes('data-engine-count="1"'));

const grid2 = renderEngineSelectorGrid({
  dataPrefix: "set",
  selectedEngine: "pi",
  engines: engines.slice(0, 2),
  statusKnown: true,
});
assert.ok(grid2.includes("engine-grid is-cols-2"));
assert.ok(grid2.includes('data-engine-count="2"'));
assert.ok(grid2.includes('data-agent-icon="codex"'));
assert.ok(grid2.includes('data-agent-icon="pi"'));
assert.ok(grid2.includes('aria-pressed="true"'));
assert.ok(!grid2.includes("engine-dot"));

const grid3 = renderEngineSelectorGrid({
  dataPrefix: "orch",
  selectedEngine: "claude-code",
  engines: engines.slice(0, 3),
  statusKnown: true,
});
assert.ok(grid3.includes("engine-grid is-cols-3"));
assert.ok(grid3.includes("is-claude-tone"));

const grid4 = renderEngineSelectorGrid({
  dataPrefix: "orch",
  selectedEngine: "codex",
  engines: engines.slice(0, 4),
  statusKnown: true,
});
assert.ok(grid4.includes("engine-grid is-cols-2"));

const grid5 = renderEngineSelectorGrid({
  dataPrefix: "orch",
  selectedEngine: "codex",
  engines: [
    ...engines,
    { ...engines[3], id: "opencode", name: "OpenCode", name_zh: "OpenCode", builtin: true },
  ],
  statusKnown: true,
});
assert.ok(grid5.includes("engine-grid is-cols-auto"));

assert.equal(renderEngineChip("codex", engines), "");
assert.ok(renderEngineChip("codex", engines, { includeCodex: true }).includes('data-agent-icon="codex"'));
assert.ok(renderEngineChip("pi", engines, { mono: true }).includes('data-agent-icon="pi"'));
assert.ok(renderEngineChip("claude-code", engines).includes('data-agent-icon="claude-code"'));
assert.ok(renderEngineBadge("claude-code", engines).includes('data-agent-icon="claude-code"'));

const cockpitStages = renderOrchestrationCockpit({
  scope: "sidebar",
  prefs: { ...basePrefs, execution_engine: "pi" },
  savedPrefs: { ...basePrefs, execution_engine: "pi" },
  modelOptions: [{ id: "gpt-6.3-astra", label: "gpt-6.3-astra" }],
  getSupportedEfforts: () => ["low", "medium", "high", "xhigh", "max"],
  domainProfiles: [],
  snapshot: null,
  accordions: { model: true, exhausted: false, profiles: false },
  engines,
});
assert.ok(cockpitStages.includes("ts-stage-agent-tag"));
assert.ok(cockpitStages.includes('agent-icon is-xs is-tone-pi'));

console.log("UI_EXECUTION_ENGINES_TESTS_OK");
"""


class TestUiExecutionEngines(unittest.TestCase):
    def test_multi_engine_ui_and_custom_creator(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("node executable not available")
        if not (UI_DIR / "node_modules" / "esbuild").exists():
            self.skipTest("ui/node_modules not installed")
        env = {
            **os.environ,
            "UI_DIR": str(UI_DIR),
            "ICONS_SRC": str(ICONS_SRC),
            "ENGINE_UI_SRC": str(ENGINE_UI_SRC),
            "AGENTS_UI_SRC": str(AGENTS_UI_SRC),
            "ORCH_UI_SRC": str(ORCH_UI_SRC),
            "SHARED_SRC": str(SHARED_SRC),
            "CONTEXT_SYNC_SRC": str(CONTEXT_SYNC_SRC),
            "I18N_SRC": str(I18N_SRC),
        }
        proc = subprocess.run(
            ["node", "--input-type=module"],
            input=_NODE_TEST_DRIVER,
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
        self.assertIn("UI_EXECUTION_ENGINES_OK" if False else "UI_EXECUTION_ENGINES_TESTS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
