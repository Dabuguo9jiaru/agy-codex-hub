import "./zod-csp.js";
import { App } from "@modelcontextprotocol/ext-apps";
import { AGY_ACCOUNTS_CSS, AgyAccountsController } from "./agy-accounts.js";
import {
  captureConfigSyncSnapshot,
  decideModelContextAction,
  decideSidebarActivationSync,
  decideSidebarInvocationSync,
  decideSidebarStatusSync,
  isCodexQuotaKnownUnavailable,
  normalizeSidebarActivation,
  normalizeSidebarInvocation,
  normalizeSidebarSync,
  updatePendingConfigSync,
  type PendingConfigSyncState,
  type SidebarInvocationEvent,
} from "./context-sync.js";
import { QUOTA_DECISIONS_CSS, QuotaDecisionsController } from "./quota-decisions.js";
import { onLangChange, t, toggleLang } from "./i18n.js";
import { ICONS, stepKindIcon } from "./icons.js";
import { ParticleOrb, resolveOrbPhase, type OrbState } from "./particle-orb.js";
import { formatPublicToolName, MCP_TOOLS } from "./tool-names.js";
import {
  APP_VERSION,
  applyThemeFromContext,
  assembleVerifiedHotReloadBundle,
  clampQuotaRaw,
  confirmDialog,
  collectWarmupDraftFromDom,
  copyWithFeedback,
  DEFAULT_REASONING_EFFORTS,
  defaultConditionForMetric,
  effortToneClass,
  escapeHtml,
  extractStructuredPayload,
  extractToolError,
  flashCopyButton,
  formatClockTime,
  formatDuration,
  formatQuotaPct,
  formatQuotaWindowShort,
  formatQuotaWindowTitle,
  formatRelativeAge,
  formatTokens,
  FROSTED_BASE_CSS,
  inspectHotReloadFirstChunk,
  installInFlightToolQueue,
  isQuotaFailureRecovered,
  isQuotaResetPassed,
  loadScopedPendingRedeemKey,
  nextSuggestedWarmupSlot,
  normalizeWarmupDraft,
  shouldAutoRefreshQuota,
  normalizeAutonomyLevel,
  normalizeDefaultProfile,
  normalizeExecutionBias,
  normalizeExhaustedBehavior,
  normalizeQuotaElasticity,
  normalizeResetCreditPolicy,
  normalizeTelemetrySnapshot,
  normalizeWrapupOwner,
  normalizeWrapupReservePct,
  openExternalLink,
  openFileInAuxPane,
  projectBasename,
  renderAccountPoolPanel,
  renderAccountSummaryBar,
  renderFileChips,
  renderGithubButton,
  renderLangButton,
  renderResetScenarioBuilder,
  formatCountdownShort,
  formatShortDateTime,
  renderTiboInsightsCard,
  renderTiboSaysBadge,
  saveScopedPendingRedeemKey,
  setElementHtmlIfChanged,
  shortCwd,
  showToast,
  sortResetConditionsByPriority,
  sortResetScenariosByPriority,
  syncResetScenariosFromDom,
  triggerButtonSpin,
  type AccountPoolPayload,
  type ConsumeResetCreditPayload,
  type DailyWarmupConfig,
  type DomainProfilePayload,
  type HotReloadChunkPayload,
  type ModelListPayload,
  type QuotaPayload,
  type QuotaWindow,
  type ResetCreditMetric,
  type SidebarSessionItem,
  type TelemetryRecord,
  type TelemetrySnapshot,
  type TiboMonitorPayload,
  type UserPrefsPayload,
} from "./shared.js";

const DEFAULT_EFFORTS: string[] = [...DEFAULT_REASONING_EFFORTS];

const DEFAULT_PREFS: UserPrefsPayload = {
  codex_enabled: false,
  default_profile: "auto",
  execution_bias: "capability_native",
  default_autonomy: "checkpoint",
  quota_elasticity: { enabled: true, mode: "balanced" },
  mode: "auto",
  manual_model: "gpt-6.2-sol",
  manual_reasoning_effort: "medium",
  auto_primary_model: "gpt-6.2-sol",
  auto_review_model: "",
  auto_effort_by_stage: {
    plan: "medium",
    execute: "high",
    review: "medium",
  },
  block_high_cost_models: true,
  quota_guard_5h_min_remaining_percent: 5,
  quota_exhausted_behavior: "auto_handback",
  handback_wrapup_owner: "antigravity",
  codex_wrapup_reserve_percent: 3,
  tibo_monitor_enabled: true,
  account_rotation_enabled: true,
  account_proactive_earliest_reset: false,
  orchestration_note: "",
  reset_credit_policy: normalizeResetCreditPolicy({
    allow_model_auto_use: false,
    min_5h_remaining_percent: 10,
    min_weekly_remaining_percent: 20,
    max_hours_to_weekly_reset: 24,
    min_reset_credits_reserve: 0,
    scenarios: [],
  }),
};

const SIDEBAR_CSS = `
${FROSTED_BASE_CSS}
${AGY_ACCOUNTS_CSS}
${QUOTA_DECISIONS_CSS}
html, body {
  width: 100%; max-width: 100%;
  height: 100%; min-height: 100%;
  margin: 0; padding: 0;
  overflow: hidden;
  box-sizing: border-box;
}
body {
  padding: 8px;
  display: flex; flex-direction: column;
}
#app {
  flex: 1 1 auto; min-height: 0; height: 100%;
  display: flex; flex-direction: column;
}
.sb-card {
  flex: 1 1 auto; min-height: 0; height: 100%;
  display: flex; flex-direction: column; gap: 8px; padding: 10px 11px;
  width: 100%; max-width: 100%; box-sizing: border-box; overflow: hidden;
}
.sb-card > * { min-width: 0; }
.sb-head {
  flex: none;
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 6px 8px; padding-bottom: 7px; border-bottom: 1px solid var(--fg-border);
}
.sb-pinned-top {
  flex: none;
  display: grid; gap: 6px;
}
.sb-card.is-drawer-open #sb-scroll-body {
  display: none;
}
#sb-drawer-host {
  flex: 1 1 auto; min-height: 0;
  display: flex; flex-direction: column;
  overflow: hidden;
}
.sb-scroll-body {
  flex: 1 1 auto; min-height: 0;
  display: flex; flex-direction: column; gap: 8px;
  overflow-y: auto; overflow-x: hidden;
  overscroll-behavior: contain;
}
.sb-scroll-body > * { flex-shrink: 0; min-width: 0; }
.sb-scroll-body::-webkit-scrollbar,
.sb-drawer-scroll::-webkit-scrollbar { width: 4px; }
.sb-scroll-body::-webkit-scrollbar-track,
.sb-drawer-scroll::-webkit-scrollbar-track { background: transparent; }
.sb-scroll-body::-webkit-scrollbar-thumb,
.sb-drawer-scroll::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--fg-muted) 26%, transparent);
  border-radius: 999px;
}
.sb-scroll-body::-webkit-scrollbar-thumb:hover,
.sb-drawer-scroll::-webkit-scrollbar-thumb:hover {
  background: color-mix(in srgb, var(--fg-muted) 46%, transparent);
}
#sb-view-banner-host { display: grid; gap: 6px; }
#sb-agy-alert-host:empty,
#sb-tibo-alert-host:empty,
#sb-quota-guard-host:empty,
#sb-quota-decision-host:empty,
#sb-drawer-host:empty,
#sb-view-banner-host:empty,
#sb-progress:empty,
#sb-steps:empty,
#sb-files:empty,
#sb-err:empty {
  display: none;
}
.sb-agy-alert {
  display: grid; gap: 6px; padding: 8px 10px; border-radius: 9px;
  border: 1px solid color-mix(in srgb, var(--fg-warn) 48%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
}
.sb-agy-alert.is-err {
  border-color: color-mix(in srgb, var(--fg-err) 52%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 10%, var(--fg-surface));
}
.sb-agy-alert-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
.sb-agy-alert-title {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-warn);
}
.sb-agy-alert.is-err .sb-agy-alert-title { color: var(--fg-err); }
.sb-agy-alert-meta { font-size: var(--fg-fs-xs); color: var(--fg-muted); }
.sb-agy-alert-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.sb-agy-alert-actions .btn { height: 24px; padding: 0 9px; font-size: var(--fg-fs-xs); }
.sb-setting-block {
  display: grid; gap: 6px; padding: 8px 9px; border-radius: 9px;
  border: 1px solid var(--fg-border);
  background: color-mix(in srgb, var(--fg-surface-2) 48%, transparent);
  transition: border-color 140ms ease, background 140ms ease;
}
.sb-setting-block.is-dirty {
  border-color: color-mix(in srgb, var(--fg-warn) 56%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 7%, var(--fg-surface-2));
}
.sb-setting-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; min-width: 0; }
.sb-pending-tag {
  display: inline-flex; align-items: center; gap: 4px; flex: none;
  padding: 1px 6px; border-radius: 999px;
  font-size: 11px; font-weight: var(--fg-w-semibold); line-height: 1.4; white-space: nowrap;
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 14%, var(--fg-surface));
  border: 1px solid color-mix(in srgb, var(--fg-warn) 40%, transparent);
}
.sb-setting-block.is-dirty .sb-seg-btn.is-active {
  background: color-mix(in srgb, var(--fg-warn) 14%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 52%, transparent);
  color: var(--fg-warn);
  box-shadow: 0 1px 2px color-mix(in srgb, var(--fg-warn) 16%, transparent);
}
.sb-unsaved-hint {
  width: 100%; font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  color: var(--fg-warn);
}
.sb-tibo-stack { display: grid; gap: 6px; }
.sb-tibo-alert {
  display: grid; gap: 6px; padding: 9px 10px; border-radius: 9px;
  border: 1px solid color-mix(in srgb, var(--fg-accent) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 9%, var(--fg-surface));
}
.sb-tibo-alert.is-inferred {
  border-color: color-mix(in srgb, var(--fg-ok) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 8%, var(--fg-surface));
}
.sb-tibo-head {
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
}
.sb-tibo-tag {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-accent);
}
.sb-tibo-alert.is-inferred .sb-tibo-tag { color: var(--fg-ok); }
.sb-tibo-age { font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.sb-tibo-time {
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text);
  line-height: 1.4;
}
.sb-tibo-hint {
  font-size: var(--fg-fs-xs); line-height: 1.45; color: var(--fg-muted);
}
.sb-tibo-text {
  font-size: var(--fg-fs-xs); line-height: var(--fg-lh-base); color: var(--fg-subtle);
  overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.sb-tibo-actions { display: flex; flex-wrap: wrap; gap: 5px; }
.sb-tibo-actions .btn { height: 24px; padding: 0 8px; font-size: var(--fg-fs-xs); }
.sb-head-left { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
.sb-head-right {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  margin-left: auto; min-width: 0;
}
.sb-head-divider { width: 1px; height: 14px; background: var(--fg-border); flex: none; }
.sb-codex-toggle {
  display: inline-flex; align-items: center; gap: 6px;
  height: 25px; padding: 0 7px 0 9px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: var(--fg-fs-xs);
  font-weight: var(--fg-w-semibold); line-height: 1; cursor: pointer; white-space: nowrap;
  transition: border-color 140ms ease, background 140ms ease, color 140ms ease;
}
.sb-codex-toggle:hover:not(:disabled) { border-color: var(--fg-border-strong); color: var(--fg-text); }
.sb-codex-toggle:disabled { opacity: 0.6; cursor: wait; }
.sb-codex-toggle.is-on {
  border-color: color-mix(in srgb, var(--fg-ok) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 12%, var(--fg-surface));
  color: var(--fg-ok);
}
.sb-codex-track {
  position: relative; width: 26px; height: 14px; border-radius: 999px; flex: none;
  background: color-mix(in srgb, var(--fg-muted) 34%, transparent);
  transition: background 160ms ease;
}
.sb-codex-toggle.is-on .sb-codex-track { background: var(--fg-ok); }
.sb-codex-thumb {
  position: absolute; top: 2px; left: 2px; width: 10px; height: 10px; border-radius: 50%;
  background: #fff; box-shadow: 0 1px 2px rgba(0, 0, 0, 0.22);
  transition: transform 160ms cubic-bezier(.22, 1, .36, 1);
}
.sb-codex-toggle.is-on .sb-codex-thumb { transform: translateX(12px); }
.sb-head .controls { flex: none; display: inline-flex; align-items: center; gap: 5px; }
.sb-head .btn {
  height: 25px; padding: 0 9px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1;
}
.sb-head-title { font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); color: var(--fg-text); letter-spacing: -0.01em; }
.sb-meta-groups { display: grid; gap: 6px; }
.sb-accounts-group {
  display: grid; gap: 0; padding: 0; border-radius: 10px;
  border: 1px solid var(--fg-border);
  background: var(--fg-surface);
  overflow: hidden;
}
#sb-account-bar-host {
  border-top: 1px solid var(--fg-border);
}
.sb-group-bar {
  container-type: inline-size;
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
  width: 100%; text-align: left;
  padding: 5px 9px; min-height: 32px; border-radius: 10px;
  background: var(--fg-surface); border: 1px solid var(--fg-border);
  font-family: var(--fg-sans); font-size: var(--fg-fs-xs); cursor: pointer;
  transition: border-color 140ms ease, background 140ms ease;
}
.sb-accounts-group .sb-group-bar {
  border: none; border-radius: 0; background: transparent;
}
.sb-group-bar:hover { border-color: var(--fg-border-strong); background: color-mix(in srgb, var(--fg-surface-2) 55%, var(--fg-surface)); }
.sb-accounts-group .sb-group-bar:hover { background: color-mix(in srgb, var(--fg-surface-2) 70%, var(--fg-surface)); }
.sb-group-bar.is-open {
  border-color: color-mix(in srgb, var(--fg-accent) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 7%, var(--fg-surface));
}
.sb-group-bar.is-alert-warn {
  border-color: color-mix(in srgb, var(--fg-warn) 58%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 7%, var(--fg-surface));
}
.sb-group-bar.is-alert-err {
  border-color: color-mix(in srgb, var(--fg-err) 60%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 7%, var(--fg-surface));
}
.sb-accounts-group .sb-group-bar.is-alert-warn {
  box-shadow: inset 3px 0 0 var(--fg-warn);
}
.sb-accounts-group .sb-group-bar.is-alert-err {
  box-shadow: inset 3px 0 0 var(--fg-err);
}
.sb-group-main {
  display: flex; align-items: center; flex-wrap: nowrap; gap: 4px;
  flex: 1; min-width: 0; overflow: hidden;
}
.sb-group-label {
  display: inline-flex; align-items: center; justify-content: flex-start;
  min-width: 54px; font-size: var(--fg-fs-xs); font-weight: var(--fg-w-bold); color: var(--fg-text);
  letter-spacing: 0.01em; flex: none; white-space: nowrap;
}
.sb-group-action {
  display: inline-flex; align-items: center; gap: 3px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); color: var(--fg-muted); flex: none;
  padding: 2px 8px; border-radius: 999px; background: var(--fg-surface-2);
  border: 1px solid var(--fg-border); white-space: nowrap;
}
@media (max-height: 500px) {
  .sb-card { padding: 7px 9px; gap: 6px; }
  .sb-head { padding-bottom: 5px; }
  .sb-group-bar { padding: 4px 8px; min-height: 28px; }
}
.sb-accounts-group .sb-group-action {
  background: var(--fg-surface-2);
}
.sb-group-bar.is-open .sb-group-action {
  color: var(--fg-accent);
  border-color: color-mix(in srgb, var(--fg-accent) 40%, var(--fg-border));
}
.sb-quota-chip {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 8px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-text); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1.35;
  white-space: nowrap;
}
.sb-quota-chip .mini-ring { width: 12px; height: 12px; flex: none; }
.sb-quota-chip.is-warn { border-color: color-mix(in srgb, var(--fg-warn) 50%, var(--fg-border)); }
.sb-quota-chip.is-err { border-color: color-mix(in srgb, var(--fg-err) 55%, var(--fg-border)); color: var(--fg-err); }
.sb-badge {
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 20px; height: 20px; padding: 0 6px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); background: var(--fg-surface-2); color: var(--fg-muted);
}
.sb-badge[hidden], .phase-pill[hidden], [hidden] { display: none !important; }
.phase-pill {
  display: inline-flex; align-items: center; gap: 4px;
  height: 22px; padding: 0 8px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1;
}
.sb-view-toggle {
  display: inline-flex; align-items: center; gap: 2px; padding: 2px;
  border-radius: 999px; background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.sb-view-btn {
  height: 21px; padding: 0 8px; border: 1px solid transparent; border-radius: 999px;
  background: transparent; color: var(--fg-muted);
  font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1;
  cursor: pointer; transition: background 140ms ease, color 140ms ease, border-color 140ms ease;
  white-space: nowrap;
}
.sb-view-btn:hover:not(.is-active) { color: var(--fg-text); }
.sb-view-btn.is-active {
  background: var(--fg-surface); color: var(--fg-accent);
  border-color: color-mix(in srgb, var(--fg-accent) 36%, transparent);
}
.sb-view-banner {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  width: 100%; text-align: left;
  padding: 5px 9px; border-radius: 8px;
  background: color-mix(in srgb, var(--fg-accent) 9%, var(--fg-surface-2));
  border: 1px solid color-mix(in srgb, var(--fg-accent) 28%, var(--fg-border));
  color: var(--fg-accent); font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1.4;
}
.sb-view-banner-main { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1; }
.sb-view-banner.is-running {
  background: color-mix(in srgb, var(--fg-accent) 10%, var(--fg-surface-2));
  border-color: color-mix(in srgb, var(--fg-accent) 34%, var(--fg-border));
  color: var(--fg-text); cursor: pointer;
}
.sb-view-banner.is-running:hover { border-color: color-mix(in srgb, var(--fg-accent) 55%, var(--fg-border)); }
.sb-tip-tag {
  display: inline-flex; align-items: center; padding: 1px 6px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); flex: none;
  background: color-mix(in srgb, var(--fg-accent) 14%, var(--fg-surface));
  color: var(--fg-accent);
}
.sb-tip-idx { font-size: var(--fg-fs-xs); color: var(--fg-subtle); flex: none; }
.sb-dot-pulse { animation: sb-pulse 1.5s ease-in-out infinite; }
@keyframes sb-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.35; } }

.ctx-pill {
  display: inline-flex; align-items: center; gap: 4px;
  height: 24px; padding: 0 9px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-text); font-family: var(--fg-sans); font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); line-height: 1;
  cursor: pointer; transition: border-color 140ms ease, background 140ms ease, color 140ms ease;
  white-space: nowrap;
}
.ctx-pill:hover { border-color: var(--fg-border-strong); background: var(--fg-surface-2); }
.ctx-pill.is-open {
  border-color: var(--fg-accent);
  background: color-mix(in srgb, var(--fg-accent) 12%, var(--fg-surface));
  color: var(--fg-accent);
}
.ctx-pill .mini-ring { width: 13px; height: 13px; flex: none; }
.ctx-pill-sub { font-size: var(--fg-fs-xs); color: var(--fg-subtle); font-weight: var(--fg-w-regular); }
.ctx-pill.is-warn { border-color: color-mix(in srgb, var(--fg-warn) 50%, var(--fg-border)); }
.ctx-pill.is-err { border-color: color-mix(in srgb, var(--fg-err) 55%, var(--fg-border)); color: var(--fg-err); }

.sb-status-bar {
  display: flex; align-items: center; flex-wrap: wrap; gap: 5px 6px;
  width: 100%; text-align: left;
  padding: 7px 9px; border-radius: 9px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); cursor: pointer;
  transition: border-color 140ms ease, background 140ms ease;
}
.sb-status-bar:hover { border-color: var(--fg-border-strong); }
.sb-status-label { font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-subtle); margin-right: 1px; }
.sb-chip {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 7px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1.5;
  background: var(--fg-surface); border: 1px solid var(--fg-border); color: var(--fg-text);
  max-width: 100%; white-space: nowrap; flex: none;
}
.sb-chip-source {
  flex: 0 1 auto; min-width: 0; max-width: 100%;
  padding: 2px 8px; white-space: normal; overflow: visible;
}
.sb-chip-source .sb-chip-text {
  display: inline; padding-block: 0; margin-block: 0;
  overflow: visible; text-overflow: clip; white-space: normal; overflow-wrap: anywhere; line-height: 1.5;
}
.sb-chip-account {
  flex: 0 1 auto; min-width: 64px; overflow-x: clip; overflow-y: visible;
}
.sb-chip-text {
  display: block; padding-block: 2px; margin-block: -2px;
  overflow-x: clip; overflow-y: visible; text-overflow: ellipsis; white-space: nowrap; min-width: 0;
}
@container (max-width: 410px) {
  .sb-group-main .sb-chip-tier { display: none; }
}
@container (max-width: 395px) {
  .sb-group-bar.has-alert .sb-chip-7d { display: none; }
  .sb-group-bar.has-alert .sb-chip-account { min-width: 44px; }
}
@container (max-width: 340px) {
  .sb-group-main { gap: 3px; }
  .sb-group-main .sb-chip { padding: 2px 5px; }
  .sb-group-main .sb-chip-account { min-width: 0; }
  .sb-group-main .sb-chip-auto,
  .sb-group-main .sb-chip-secondary { display: none; }
  .sb-group-bar.has-dirty .sb-chip-switch,
  .sb-group-bar.has-dirty .sb-chip-strat,
  .sb-group-bar.has-dirty .sb-chip-scope { display: none; }
}
@container (max-width: 310px) {
  .sb-group-bar.has-alert .sb-chip-account { display: none; }
  .sb-group-main .sb-chip-scope { display: none; }
}
.sb-accounts-group .sb-chip:not(.is-on):not(.is-off):not(.is-custom):not(.is-warn):not(.is-err) {
  background: var(--fg-surface-2);
}
.sb-chip.is-warn {
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 40%, transparent);
}
.sb-chip.is-err {
  color: var(--fg-err);
  background: color-mix(in srgb, var(--fg-err) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-err) 42%, transparent);
}
.sb-chip-dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; flex: none; }
.sb-chip.is-on {
  color: var(--fg-ok);
  background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 32%, transparent);
}
.sb-chip.is-off {
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 36%, transparent);
}
.sb-chip.is-custom {
  color: var(--fg-accent);
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 32%, transparent);
}
.sb-chip.is-muted { color: var(--fg-muted); }
.sb-chip.is-dirty {
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 40%, transparent);
  font-weight: var(--fg-w-semibold);
}
.sb-chip.is-strat-balanced {
  color: var(--fg-ok);
  background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 32%, transparent);
}
.sb-chip.is-strat-codex {
  color: var(--fg-accent);
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 32%, transparent);
}
.sb-chip.is-mode-auto {
  color: var(--fg-violet);
  background: color-mix(in srgb, var(--fg-violet) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-violet) 32%, transparent);
}
.sb-chip.is-mode-manual {
  color: var(--fg-info);
  background: color-mix(in srgb, var(--fg-info) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-info) 32%, transparent);
}
.sb-chip.is-exhausted-ask {
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 34%, transparent);
}
.sb-chip.is-exhausted-wait {
  color: var(--fg-info);
  background: color-mix(in srgb, var(--fg-info) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-info) 32%, transparent);
}
.sb-chip.is-effort-low {
  color: var(--fg-ok);
  background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 32%, transparent);
}
.sb-chip.is-effort-medium {
  color: var(--fg-info);
  background: color-mix(in srgb, var(--fg-info) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-info) 32%, transparent);
}
.sb-chip.is-effort-high {
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 36%, transparent);
}
.sb-chip.is-effort-xhigh {
  color: var(--fg-violet);
  background: color-mix(in srgb, var(--fg-violet) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-violet) 36%, transparent);
}
.sb-chip.is-effort-ultra {
  color: var(--fg-err);
  background: color-mix(in srgb, var(--fg-err) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-err) 38%, transparent);
}

.sb-drawer {
  flex: 1 1 auto; min-height: 0;
  display: flex; flex-direction: column; gap: 8px;
  padding: 10px 11px; border-radius: 10px;
  border: 1px solid var(--fg-border-strong);
  background: color-mix(in srgb, var(--fg-surface-2) 65%, var(--fg-surface));
  overflow: hidden;
}
.sb-drawer-fixed {
  flex: none;
  display: grid; gap: 8px;
}
.sb-drawer-scroll {
  flex: 1 1 auto; min-height: 0;
  display: flex; flex-direction: column; gap: 10px;
  overflow-y: auto; overflow-x: hidden;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  padding-right: 2px;
}
.sb-drawer-scroll > * { flex-shrink: 0; min-width: 0; }
.sb-drawer-scroll .agy-head {
  position: sticky;
  top: 0;
  z-index: 3;
  padding: 2px 0 7px;
  margin-top: -2px;
  border-bottom: 1px solid var(--fg-border);
  background: color-mix(in srgb, var(--fg-surface-2) 94%, var(--fg-surface));
  backdrop-filter: blur(8px);
}
.sb-drawer-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.sb-drawer-title { font-size: var(--fg-fs-base); font-weight: var(--fg-w-semibold); color: var(--fg-text); display: inline-flex; align-items: center; gap: 6px; }
.sb-drawer-sub { font-size: var(--fg-fs-xs); color: var(--fg-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sb-drawer-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }

.sb-q-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
.sb-q-box {
  display: grid; gap: 6px; padding: 9px 10px; border-radius: 8px;
  background: var(--fg-surface); border: 1px solid var(--fg-border); min-width: 0;
}
.sb-q-box.is-warn { border-color: color-mix(in srgb, var(--fg-warn) 48%, var(--fg-border)); }
.sb-q-box.is-err { border-color: color-mix(in srgb, var(--fg-err) 52%, var(--fg-border)); }
.sb-q-top { display: flex; justify-content: space-between; align-items: baseline; gap: 6px; font-size: var(--fg-fs-sm); }
.sb-q-name { color: var(--fg-muted); font-weight: var(--fg-w-medium); }
.sb-q-rem { color: var(--fg-text); font-weight: var(--fg-w-semibold); }
.sb-q-rem.is-ok { color: var(--fg-ok); }
.sb-q-rem.is-warn { color: var(--fg-warn); }
.sb-q-rem.is-err { color: var(--fg-err); }
.sb-q-bar { height: 6px; border-radius: 999px; overflow: hidden; background: color-mix(in srgb, var(--fg-muted) 18%, transparent); }
.sb-q-fill { height: 100%; border-radius: inherit; transition: width 260ms ease; }
.sb-q-fill.q-ok { background: var(--fg-ok); }
.sb-q-fill.q-warn { background: var(--fg-warn); }
.sb-q-fill.q-err { background: var(--fg-err); }
.sb-q-foot { display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: var(--fg-fs-xs); color: var(--fg-subtle); flex-wrap: wrap; }
.sb-q-status-tag { font-weight: var(--fg-w-semibold); }
.sb-q-status-tag.is-warn { color: var(--fg-warn); }
.sb-q-status-tag.is-err { color: var(--fg-err); }

.sb-credit-row {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
  padding: 8px 9px; border-radius: 8px; background: var(--fg-surface); border: 1px solid var(--fg-border);
}
.sb-confirm-bar {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
  padding: 8px 9px; border-radius: 8px;
  border: 1px solid color-mix(in srgb, var(--fg-warn) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
  font-size: var(--fg-fs-sm); color: var(--fg-text);
}

.sb-seg {
  display: inline-grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 3px;
  border-radius: 9px; background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.sb-seg.is-3col {
  grid-template-columns: repeat(3, minmax(0, 1fr));
  width: 100%;
}
.sb-seg.is-3col .sb-seg-btn {
  padding: 6px 5px;
  gap: 3px;
  font-size: var(--fg-fs-xs);
  line-height: 1.3;
  white-space: normal;
  text-align: center;
  min-width: 0;
}
.sb-seg-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 4px;
  border: 1px solid transparent; border-radius: 7px; padding: 5px 8px;
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium);
  background: transparent; color: var(--fg-muted); cursor: pointer; white-space: nowrap;
  transition: background 140ms ease, color 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
}
.sb-seg-btn:hover:not(.is-active) { color: var(--fg-text); background: color-mix(in srgb, var(--fg-surface) 60%, transparent); }
.sb-seg-btn.is-active {
  background: color-mix(in srgb, var(--fg-accent) 13%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 44%, transparent);
  color: var(--fg-accent);
  box-shadow: 0 1px 2px color-mix(in srgb, var(--fg-accent) 14%, transparent);
}
.sb-seg-btn.is-active.is-warn-tone {
  background: color-mix(in srgb, var(--fg-warn) 14%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 48%, transparent);
  color: var(--fg-warn);
  box-shadow: 0 1px 2px color-mix(in srgb, var(--fg-warn) 14%, transparent);
}
.sb-seg-live {
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); padding: 0 5px; border-radius: 999px;
  background: color-mix(in srgb, var(--fg-ok) 14%, transparent); color: var(--fg-ok); white-space: nowrap;
}
.sb-desc { font-size: var(--fg-fs-sm); color: var(--fg-subtle); line-height: var(--fg-lh-base); }

.sb-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.sb-form-grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(105px, 1fr)); gap: 7px; }
.sb-field { display: grid; gap: 4px; min-width: 0; }
.sb-field label { font-size: var(--fg-fs-sm); color: var(--fg-muted); font-weight: var(--fg-w-medium); }
.sb-field-inline { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.sb-field-inline label { flex: 1; min-width: 0; }
.sb-field-inline .sb-input { width: 76px; flex: none; text-align: center; }
.sb-input, .sb-select {
  width: 100%; min-width: 0; box-sizing: border-box;
  height: 29px; padding: 0 8px; border-radius: 7px;
  border: 1px solid var(--fg-border); background: var(--fg-surface); color: var(--fg-text);
  font-size: var(--fg-fs-sm); font-family: inherit;
}
.sb-input:focus, .sb-select:focus { outline: none; border-color: var(--fg-accent); }
.sb-check {
  display: flex; align-items: center; gap: 7px; font-size: var(--fg-fs-sm); color: var(--fg-text);
  cursor: pointer; user-select: none;
}
.sb-check input { accent-color: var(--fg-accent); margin: 0; }
.sb-divider { height: 1px; background: var(--fg-border); }
.sb-form-foot { display: flex; align-items: center; justify-content: flex-end; gap: 6px; }
.btn.btn-primary {
  background: var(--fg-accent, #2563eb);
  color: var(--fg-accent-ink, #ffffff);
  border-color: transparent;
}
.btn.btn-primary:hover {
  background: color-mix(in srgb, var(--fg-accent, #2563eb) 90%, #000);
  color: var(--fg-accent-ink, #ffffff);
  border-color: transparent;
}

.sb-hero { display: flex; align-items: flex-start; gap: 11px; min-width: 0; }
.sb-orb { width: 38px; height: 38px; flex: none; display: grid; place-items: center; margin-top: 1px; }
.sb-info { flex: 1; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px; }
.sb-title-row { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 2px 8px; min-width: 0; }
.sb-title { font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); color: var(--fg-text); letter-spacing: -0.01em; }
.sb-meta { font-size: var(--fg-fs-xs); color: var(--fg-muted); flex: none; white-space: nowrap; }
.sb-prompt {
  font-size: var(--fg-fs-sm); line-height: 1.5; color: var(--fg-muted);
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical;
  overflow: hidden; overflow-wrap: anywhere; word-break: break-word;
}

.dot-progress { display: flex; align-items: center; gap: 8px; padding: 2px 0; min-width: 0; }
.dot-pill {
  height: 6px; border-radius: 999px; background: var(--fg-text); opacity: 0.78;
  transition: width 280ms cubic-bezier(.22,1,.36,1), background 200ms ease;
}
.dot-pill.is-done { background: var(--fg-ok); opacity: 0.86; }
.dot-pill.is-handback { background: var(--fg-info); opacity: 0.86; }
.dot-pill.is-waiting { background: var(--fg-warn); opacity: 0.86; }
.dot-pill.is-failed { background: var(--fg-err); opacity: 0.86; }
.dot-ticks { display: flex; flex: 1; justify-content: space-between; align-items: center; gap: 4px; }
.dot-tick { width: 3.5px; height: 3.5px; border-radius: 50%; background: var(--fg-border-strong); }
.dot-progress-num {
  flex: none; font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-muted); white-space: nowrap;
}
.sb-exec-panel {
  flex: 0 0 auto; display: flex; flex-direction: column; gap: 8px;
  padding: 10px 11px; border-radius: 10px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  min-width: 0;
}
.sb-exec-head {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 6px 8px; padding-bottom: 8px; border-bottom: 1px solid var(--fg-border);
}
.sb-exec-head-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.sb-exec-head-right { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-left: auto; }
.sb-exec-head .btn {
  height: 23px; padding: 0 8px; border-radius: 999px; font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
}
.sb-exec-title { font-size: var(--fg-fs-base); font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.sb-task-tags { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; }
.sb-task-tags:empty { display: none; }

.step-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 3px; }
.step-item {
  display: flex; align-items: flex-start; gap: 7px; min-width: 0;
  padding: 5px 7px; border-radius: 7px;
  font-size: var(--fg-fs-sm); line-height: 1.45; color: var(--fg-muted);
  transition: background 160ms ease, color 160ms ease;
}
.step-item.is-active { background: var(--fg-surface-2); color: var(--fg-text); font-weight: var(--fg-w-medium); }
.step-icon { width: 14px; height: 14px; flex: none; display: grid; place-items: center; margin-top: 2px; }
.step-icon.is-pulse { animation: sb-pulse 1.5s ease-in-out infinite; }
@keyframes sb-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.42; } }
.step-label {
  flex: 1; min-width: 0;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; overflow-wrap: anywhere; word-break: break-word;
}
.step-time { flex: none; white-space: nowrap; font-size: var(--fg-fs-xs); margin-top: 2px; }

.sb-files { display: grid; gap: 6px; padding-top: 2px; }
.sb-files-title { font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-subtle); }
.sb-err {
  padding: 8px 10px; border-radius: var(--fg-radius-sm);
  background: color-mix(in srgb, var(--fg-err) 10%, transparent);
  color: var(--fg-err); font-size: var(--fg-fs-sm); line-height: var(--fg-lh-base); overflow-wrap: anywhere;
}
.sb-state-note {
  display: grid; gap: 4px; padding: 8px 10px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); font-size: var(--fg-fs-xs); line-height: 1.48;
  color: var(--fg-text); overflow-wrap: anywhere;
}
.sb-state-note.is-handback {
  background: color-mix(in srgb, var(--fg-info) 9%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-info) 34%, var(--fg-border));
}
.sb-state-note.is-waiting {
  background: color-mix(in srgb, var(--fg-warn) 9%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 36%, var(--fg-border));
}
.sb-state-note-head {
  display: inline-flex; align-items: center; gap: 6px;
  font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.sb-state-note.is-handback .sb-state-note-head { color: var(--fg-info); }
.sb-state-note.is-waiting .sb-state-note-head { color: var(--fg-warn); }
.sb-foot {
  margin-top: 2px;
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 4px 8px;
  padding-top: 8px; border-top: 1px solid var(--fg-border);
  font-size: var(--fg-fs-xs); color: var(--fg-subtle); min-width: 0;
}
#sb-foot:empty { display: none; }
.sb-foot .btn { height: 24px; padding: 0 9px; font-size: var(--fg-fs-xs); }
.sb-foot-cwd { min-width: 0; overflow-wrap: anywhere; text-align: right; }
.sb-scope-select {
  max-width: 145px; height: 24px; padding: 0 6px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-muted); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); cursor: pointer;
}
.sb-scope-select:focus { outline: none; border-color: var(--fg-accent); }
`;

const existingStyle = document.getElementById("sb-bundle-style") as HTMLStyleElement | null;
const style = existingStyle ?? document.createElement("style");
style.id = "sb-bundle-style";
style.textContent = SIDEBAR_CSS;
if (!existingStyle) document.head.append(style);

type HotSidebarState = {
  app: App;
  hostContext: ReturnType<App["getHostContext"]>;
  sessionKey: string | null;
  hostBoundSessionKey?: string | null;
  sessionBindingMode?: "explicit" | "auto_restored" | "unbound";
  pendingConfigSync?: PendingConfigSyncState;
  pageBootMs?: number;
  lastSeenActivationSeq?: number;
  lastSeenSyncSeq?: number;
  lastSeenInvocationSeq?: number;
  activeDrawer: "accounts" | "agy" | "quota" | "model" | null;
  telemetryViewMode: "session" | "all";
  hasUserToggledView: boolean;
  reloaded?: boolean;
};

const hotWin = window as unknown as {
  __CODEX_SIDEBAR_HOT__?: HotSidebarState;
  __CODEX_SIDEBAR_HASH__?: string;
};
const hotState = hotWin.__CODEX_SIDEBAR_HOT__;
if (hotState) {
  delete hotWin.__CODEX_SIDEBAR_HOT__;
}
const currentBuildHash =
  hotWin.__CODEX_SIDEBAR_HASH__ ||
  document.querySelector('meta[name="codex-ui-hash"]')?.getAttribute("content") ||
  "";

const root = document.getElementById("app") as HTMLDivElement;
const app = hotState?.app ?? new App({ name: "AGY-Codex Status", version: APP_VERSION }, {}, { autoResize: false });
installInFlightToolQueue(app, 3);
let lastSyncedAgyAlertSig = "";
const agyCtrl = new AgyAccountsController({
  app,
  surface: "sidebar",
  isVisible: () => activeDrawer === "agy",
  onStateChange: () => {
    renderAgyTopBar();
    renderAgyCollapsedAlertBanner();
    const alert = agyCtrl.getCollapsedAlert();
    const nextSig = `${agyCtrl.loadError ? "err" : agyCtrl.overview?.offloadAdvice?.status ?? "unknown"}|${
      alert ? `${alert.status}:${alert.h5}:${alert.w7}:${alert.secondaryPoolUsable}:${alert.resetsAtIso || ""}` : ""
    }`;
    if (prefsLoaded && nextSig !== lastSyncedAgyAlertSig) {
      lastSyncedAgyAlertSig = nextSig;
      void syncConversationContext(prefsData);
      refreshQuotaDecisionsScoped(true);
    }
  },
  isCodexEnabled: () => prefsLoaded && !prefsLoadFailed && prefsData.codex_enabled !== false,
});
const lifecycleTimers: number[] = [];
const lifecycleAbort = new AbortController();
const quotaDecisionsCtrl = new QuotaDecisionsController({
  app,
  getSessionKey: () => (telemetryViewMode === "session" ? currentSessionKey : hostBoundSessionKey),
  shouldPoll: () => (hasAppliedDefaultView || prefsLoaded) && (telemetryViewMode === "all" || Boolean(currentSessionKey)),
  onStateChange: () => {
    if (prefsLoaded) {
      void syncConversationContext(prefsData);
    }
  },
  onResolved: (payload) => {
    if (payload.updated_prefs) {
      void fetchPrefs(false);
    }
    void fetchTelemetry();
  },
});

function cleanupSidebarLifecycle(): void {
  agyCtrl.dispose();
  quotaDecisionsCtrl.dispose();
  for (const id of lifecycleTimers) {
    window.clearInterval(id);
  }
  lifecycleTimers.length = 0;
  if (loginPollTimer !== null) {
    window.clearInterval(loginPollTimer);
    loginPollTimer = null;
  }
  lifecycleAbort.abort();
  orb?.destroy();
  orb = null;
}

let snapshot: TelemetrySnapshot | null = null;
let quotaData: QuotaPayload | null = null;
let quotaReqSeq = 0;
let accountPoolData: AccountPoolPayload | null = null;
let accountPoolReqSeq = 0;
let accountPoolError: string | null = null;
let accountPoolLoading = false;
let accountBusy = false;
let loginPollTimer: number | null = null;
let lastNotifiedLoginTs: number | null = null;
let tiboData: TiboMonitorPayload | null = null;
let tiboChecking = false;
let tiboPendingRefresh = false;
let tiboPendingForce = false;
let prefsData: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let draftPrefs: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let modelList: ModelListPayload["models"] = [];
let sidebarDomainProfiles: DomainProfilePayload[] = [];
let modelListSessionKey: string | null = null;
let modelListAccountId: string | null = null;
let committedCodexAccountId = "";
let modelsReqSeq = 0;
let lastRedeemError: string | null = null;
let selectedCreditId = "";
let lastQuotaGuardKey = "";
let lastCodexQuotaUnavailable = false;
const REDEEM_KEY_STORAGE = "codex_mcp_pending_redeem_key";

function loadSessionStorageKey(storageKey: string): string | null {
  try {
    const val = window.sessionStorage.getItem(storageKey);
    return val && val.trim() ? val.trim() : null;
  } catch {
    return null;
  }
}

function saveSessionStorageKey(storageKey: string, val: string | null): void {
  try {
    if (val && val.trim()) window.sessionStorage.setItem(storageKey, val.trim());
    else window.sessionStorage.removeItem(storageKey);
  } catch {
    // Ignore storage errors in sandboxed frames.
  }
}

function loadPendingRedeemKey(accountId?: string | null): string | null {
  const aid = accountId ?? currentActiveCodexAccountId();
  return loadScopedPendingRedeemKey(aid);
}

function savePendingRedeemKey(key: string | null, accountId?: string | null): void {
  pendingRedeemKey = key;
  const aid = accountId ?? confirmRedeemAccountId ?? currentActiveCodexAccountId();
  saveScopedPendingRedeemKey(key, aid);
}

let activeDrawer: "accounts" | "agy" | "quota" | "model" | null = hotState?.activeDrawer ?? null;
const drawerScrollTop: Record<string, number> = {};
let quotaPoolResyncInFlight = false;
let confirmResetOpen = false;
let confirmRedeemAccountId: string | null = null;
let redeemingCredit = false;
let pendingRedeemKey: string | null = null;
let warmupDraft: DailyWarmupConfig | null = null;
let warmupSaving = false;
let warmupRunning = false;
let codexAutoDetailsOpen = false;
let codexWarmupDetailsOpen = false;
let sbAutoCreditDetailsOpen = false;
let sbTiboDetailsOpen = false;
let orb = null as ParticleOrb | null;
const modelsInFlightByKey = new Map<string, Promise<void>>();
let accountPoolInFlightPromise: Promise<boolean> | null = null;
let prefsInFlightKey: string | null = null;
let prefsInFlightPromise: Promise<void> | null = null;
const quotaInFlightByKey = new Map<string, Promise<void>>();
let liveStartMono: number | null = null;
let liveCallId: string | null = null;
let stickyLiveCallId: string | null = null;
let telemetryPollTimer: number | null = null;
let livePhase: OrbState = "idle";
let currentCwd = "";
let currentThreadId = "";
let lastRenderSig = "";
let prefsReqSeq = 0;
let telemetryReqSeq = 0;
let telemetryInFlightKey: string | null = null;
let prefsLoading = false;
let prefsLoaded = false;
let prefsLoadFailed = false;
let contextClearPending = false;
let latestSessionSaveId = 0;
let inFlightSessionSave: {
  saveId: number;
  payload: Record<string, unknown>;
  options: { accountOnly?: boolean; toastOnSuccess?: string };
  targetKey: string | null;
} | null = null;
type TelemetryViewMode = "session" | "all";
let telemetryViewMode: TelemetryViewMode = hotState?.telemetryViewMode ?? "session";
let hasUserToggledView = Boolean(hotState?.hasUserToggledView);
let hasAppliedDefaultView = Boolean(hotState?.hasUserToggledView);
let runningTipIndex = Math.floor(Math.random() * 9);
let lastBannerSig = "";
let displayedRecord: TelemetryRecord | null = null;
let dismissedRecordId: string | null = loadSessionStorageKey("codex_mcp_dismissed_record_id");
let currentSessionKey: string | null = hotState?.sessionKey ?? null;
const storedSessionMode = hotState?.sessionBindingMode ?? null;
let sessionBindingMode: "explicit" | "auto_restored" | "unbound" = currentSessionKey
  ? storedSessionMode === "auto_restored"
    ? "auto_restored"
    : "explicit"
  : "unbound";
let hostBoundSessionKey: string | null = hotState?.hostBoundSessionKey ?? null;
let hostContextSessionKey: string | null = null;
const pageBootMs: number =
  typeof hotState?.pageBootMs === "number" && Number.isFinite(hotState.pageBootMs) && hotState.pageBootMs > 0
    ? hotState.pageBootMs
    : Date.now();
let activationSyncInitialized = Boolean(hotState && typeof hotState.lastSeenActivationSeq === "number");
let lastSeenActivationSeq = hotState?.lastSeenActivationSeq ?? 0;
let statusSyncInitialized = Boolean(hotState && typeof hotState.lastSeenSyncSeq === "number");
let lastSeenSyncSeq = hotState?.lastSeenSyncSeq ?? 0;
let invocationSyncInitialized = Boolean(hotState && typeof hotState.lastSeenInvocationSeq === "number");
let lastSeenInvocationSeq = hotState?.lastSeenInvocationSeq ?? 0;
let pendingInvocationWhileSaving: SidebarInvocationEvent | null = null;
let draftSessionKey: string | null = hostBoundSessionKey;
let suppressTempReplayForKey: string | null = null;
let currentSessionTitle: string | null = null;
let recentSessions: SidebarSessionItem[] = [];
let bindingGeneration = 0;
const pendingToolInputGensByKey = new Map<string, number>();
const pendingTempAdoptionByKey = new Map<string, string>();
let pendingAnonToolInputGen: number | null = null;
let viewPersistInFlight = false;
let viewPersistQueuedMode: TelemetryViewMode | null = null;
let pendingConfigSync: PendingConfigSyncState = hotState?.pendingConfigSync ?? null;
let lastSyncedContextSig = "";
let lastSyncedContextKey = "";
let contextSyncInFlight = false;
let contextSyncPendingPrefs: UserPrefsPayload | null = null;

const HOST_SESSION_KEY_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{2,63}$/;

function isPermanentKeyProtected(nextKey: string | null | undefined): boolean {
  return Boolean(currentSessionKey && !currentSessionKey.startsWith("conv-") && nextKey?.startsWith("conv-"));
}

function clearDisplayedExecutionState(): void {
  snapshot = null;
  displayedRecord = null;
  currentCwd = "";
  currentThreadId = "";
  liveCallId = null;
  liveStartMono = null;
  stickyLiveCallId = null;
}

function bumpBindingGeneration(clearDisplay = true): number {
  bindingGeneration += 1;
  telemetryReqSeq += 1;
  if (clearDisplay) clearDisplayedExecutionState();
  return bindingGeneration;
}

function refreshQuotaDecisionsScoped(force = false): void {
  if (!hasAppliedDefaultView && !prefsLoaded) return;
  if (telemetryViewMode === "session" && !currentSessionKey) {
    quotaDecisionsCtrl.stopPolling();
    return;
  }
  void quotaDecisionsCtrl.fetchDecisions(force);
}

function commitSessionKey(
  nextKey: string,
  mode: "explicit" | "auto_restored" = "explicit",
  opts: { isHostConfirmed?: boolean } = {},
): boolean {
  if (isPermanentKeyProtected(nextKey)) return false;
  if (
    mode === "auto_restored" &&
    currentSessionKey &&
    !currentSessionKey.startsWith("conv-") &&
    sessionBindingMode === "explicit" &&
    currentSessionKey !== nextKey
  ) {
    return false;
  }
  const hostBoundChanged = Boolean(opts.isHostConfirmed && hostBoundSessionKey !== nextKey);
  if (opts.isHostConfirmed) {
    hostBoundSessionKey = nextKey;
  }
  const keyChanged = currentSessionKey !== nextKey;
  if (!keyChanged) {
    const modeUpgraded = mode === "explicit" && sessionBindingMode !== "explicit";
    if (modeUpgraded) {
      sessionBindingMode = "explicit";
    }
    return hostBoundChanged || modeUpgraded;
  }
  currentSessionKey = nextKey;
  currentSessionTitle = null;
  sessionBindingMode = mode;
  onSidebarSessionIdentityChanged();
  quotaDecisionsCtrl.onSessionKeyChanged();
  return true;
}

function getBoundSessionDisplayLabel(): string | null {
  if (!currentSessionKey || currentSessionKey.startsWith("conv-")) return null;
  return (
    currentSessionTitle ||
    snapshot?.session_titles?.[currentSessionKey] ||
    recentSessions.find((s) => s.session_key === currentSessionKey)?.title ||
    currentSessionKey.slice(0, 8)
  );
}

function syncSessionMetadataFromSnapshot(data: TelemetrySnapshot): void {
  const prevLabel = getBoundSessionDisplayLabel();
  if (Array.isArray(data.recent_sessions)) {
    recentSessions = data.recent_sessions;
  }
  const activeKey = currentSessionKey || data.resolved_session_key || null;
  if (activeKey) {
    const titleFromSnap =
      (data.resolved_session_key === activeKey && data.session_title) ||
      data.session_titles?.[activeKey] ||
      recentSessions.find((s) => s.session_key === activeKey)?.title ||
      null;
    currentSessionTitle = titleFromSnap;
  }
  if (getBoundSessionDisplayLabel() !== prevLabel) {
    renderTopCodexToggle();
    renderEffectiveStatusBar();
  }
}

async function persistSidebarDefaultView(nextMode: TelemetryViewMode): Promise<void> {
  prefsData.sidebar_default_view = nextMode;
  draftPrefs.sidebar_default_view = nextMode;
  viewPersistQueuedMode = nextMode;
  if (viewPersistInFlight) return;
  viewPersistInFlight = true;
  try {
    while (viewPersistQueuedMode) {
      const targetMode = viewPersistQueuedMode;
      viewPersistQueuedMode = null;
      try {
        const res = await app.callServerTool({
          name: MCP_TOOLS.APP_SET_PREFS,
          arguments: { sidebar_default_view: targetMode },
        });
        if (res?.isError && !viewPersistQueuedMode) {
          showToast(t("sbSaveFailed"), true);
        }
      } catch {
        if (!viewPersistQueuedMode) {
          showToast(t("sbSaveFailed"), true);
        }
      }
    }
  } finally {
    viewPersistInFlight = false;
  }
}

function extractHostConversationKey(ctx: unknown): string | null {
  if (!ctx || typeof ctx !== "object") return null;
  const rec = ctx as Record<string, unknown>;
  for (const field of ["conversationId", "conversation_id", "sessionKey", "session_key"]) {
    const raw = rec[field];
    if (typeof raw === "string") {
      const trimmed = raw.trim();
      if (HOST_SESSION_KEY_RE.test(trimmed)) return trimmed;
    }
  }
  return null;
}

function isSidebarCodexQuotaUnavailable(): boolean {
  const wrapupOwner = normalizeWrapupOwner(prefsData.handback_wrapup_owner);
  const basePct = Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5);
  const reservePct = wrapupOwner === "codex" ? normalizeWrapupReservePct(prefsData.codex_wrapup_reserve_percent) : 0;
  return isCodexQuotaKnownUnavailable({
    quota: quotaData,
    pool: accountPoolData,
    thresholdPct: Math.min(50, basePct + reservePct),
  });
}

function syncCodexQuotaUnavailableBoundary(): void {
  const unavailable = isSidebarCodexQuotaUnavailable();
  if (unavailable !== lastCodexQuotaUnavailable) {
    lastCodexQuotaUnavailable = unavailable;
    if (unavailable) {
      pendingConfigSync = null;
    }
    renderHeaderPills();
    void syncConversationContext(prefsData);
  }
}

function generateSessionKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `conv-${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`;
  }
  return `conv-${Date.now().toString(36)}-${Math.random().toString(16).slice(2, 8)}`;
}

function buildAgyAlertLine(agyAlert: ReturnType<AgyAccountsController["getCollapsedAlert"]>): string {
  if (!agyAlert) return "";
  const agyReset = agyAlert.resetsAtIso || "unknown";
  const agyWait = agyAlert.resumeWaitSec !== null ? String(agyAlert.resumeWaitSec) : "null";
  const agyDirective = agyAlert.secondaryPoolUsable
    ? "AGY Gemini primary pool is low/exhausted with no healthy AGY standby; the secondary AGY pool (Claude / GPT) is usable."
    : `ACTION REQUIRED: Call ask_question before running heavy Antigravity turns. Offer available choices: ${[
        agyAlert.resumeWaitSec !== null ? `wait for AGY reset via schedule(DurationSeconds=${agyAlert.resumeWaitSec})` : null,
        "cancel / pause manually",
      ]
        .filter(Boolean)
        .join(", ")}.`;
  return `\nagy_quota=${agyAlert.status}(gemini_5h=${agyAlert.h5 ?? "?"}%; gemini_7d=${agyAlert.w7 ?? "?"}%; threshold<=${agyAlert.thresholdPct}%; secondary_usable=${agyAlert.secondaryPoolUsable}; resets_at=${agyReset}; resume_wait_sec=${agyWait}) | ${agyDirective}`;
}

function buildUnboundAgyAlertText(agyAlert: NonNullable<ReturnType<AgyAccountsController["getCollapsedAlert"]>>): string {
  return ["[AGY Quota Alert | unbound=true]", buildAgyAlertLine(agyAlert).trim()].join("\n");
}

function buildModelContextText(
  key: string,
  p: UserPrefsPayload,
  opts: { includeDisableAck?: boolean } = {},
): string {
  const policyVer = p.routing_policy?.policy_version || "v3";
  const profile = normalizeDefaultProfile(p.default_profile);
  const bias = normalizeExecutionBias(p.execution_bias);
  const autonomy = normalizeAutonomyLevel(p.default_autonomy);
  const elastic = normalizeQuotaElasticity(p.quota_elasticity);
  const routeClause = `policy=${policyVer} | profile=${profile} | execution_bias=${bias} | autonomy=${autonomy} | quota_elasticity=${elastic.enabled ? elastic.mode : "off"}`;
  const exhaustedBehavior = normalizeExhaustedBehavior(p.quota_exhausted_behavior);
  const guard = quotaData?.quota_guard;
  const agyAlert = agyCtrl.getCollapsedAlert();
  const backendDisp = guard?.disposition;
  const clientAgyStatus = agyCtrl.loadError ? "unknown" : agyCtrl.overview?.offloadAdvice?.status ?? "unknown";
  const agyAvailability: "usable" | "exhausted" | "unknown" =
    backendDisp?.agy_availability === "usable" ||
    backendDisp?.agy_availability === "exhausted" ||
    backendDisp?.agy_availability === "unknown"
      ? backendDisp.agy_availability
      : clientAgyStatus === "exhausted_no_standby" || agyAlert?.status === "exhausted_no_standby"
        ? "exhausted"
        : clientAgyStatus === "healthy" ||
            clientAgyStatus === "standby_available" ||
            clientAgyStatus === "low_no_standby"
          ? "usable"
          : "unknown";
  const agyUsable = agyAvailability === "usable" && !agyCtrl.loadError;
  const agyExhausted = agyAvailability === "exhausted";
  const agyUnknown = !agyUsable && !agyExhausted;
  const hasKnownReset = Boolean(guard && !guard.reset_estimated && (guard.resets_at_iso || guard.resets_at));
  const resetText = hasKnownReset ? String(guard?.resets_at_iso || guard?.resets_at) : "unknown";
  const computedWaitSec =
    hasKnownReset
      ? (typeof backendDisp?.resume_wait_sec === "number"
          ? backendDisp.resume_wait_sec
          : typeof guard?.seconds_until_reset === "number"
            ? Math.max(60, guard.seconds_until_reset + 60)
            : null)
      : null;
  const guardLine =
    p.codex_enabled !== false && guard?.paused
      ? guard.can_rotate
        ? `\nquota_guard=waiting_rotation(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; next=${guard.next_available_account || "standby"}) | Healthy Codex standby is available; wait for in-flight turn drain/cooldown and automatic account rotation instead of duplicating queued Codex tasks locally.`
        : exhaustedBehavior === "wait_for_reset" && hasKnownReset && computedWaitSec !== null
          ? `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=${resetText}; resume_wait_sec=${computedWaitSec}; policy=wait_for_reset; action_required=wait_for_reset) | No eligible Codex standby remains. Auto-wait policy is active (+60s quota refresh buffer): call schedule(DurationSeconds=${computedWaitSec}, Prompt=<self-contained resume brief>) and end the turn with no further tool calls so Reactive Wakeup automatically continues the task after reset without requiring the user to reply.`
          : agyExhausted
            ? hasKnownReset
              ? `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=${resetText}; policy=${exhaustedBehavior}; action_required=ask_user_choice; agy_exhausted=true) | No eligible Codex standby remains and AGY Gemini is also exhausted. Do NOT offer or execute Antigravity local handback; call ask_question to choose waiting for reset via schedule once resets_at passes${agyAlert?.secondaryPoolUsable ? ", switching to the secondary AGY pool (Claude / GPT)" : ""}, or cancelling.`
              : `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=unknown; policy=${exhaustedBehavior}; action_required=ask_user_choice; agy_exhausted=true) | No eligible Codex standby remains and AGY Gemini is also exhausted (reset time unknown). Do NOT call schedule or hand back to Antigravity Gemini; call ask_question to choose ${agyAlert?.secondaryPoolUsable ? "switching to the secondary AGY pool (Claude / GPT) or " : ""}cancelling/pausing manually.`
            : agyUnknown
              ? hasKnownReset
                ? `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=${resetText}; policy=${exhaustedBehavior}; action_required=ask_user_choice; agy_status=unknown; solo_antigravity_mode=false) | No eligible Codex standby remains and AGY quota status is currently unknown. Do NOT blindly auto-handback; call ask_question so the user can choose between handing back locally, waiting for reset via schedule once resets_at passes, or cancelling.`
                : `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=unknown; policy=${exhaustedBehavior}; action_required=ask_user_choice; agy_status=unknown; solo_antigravity_mode=false) | No eligible Codex standby remains, AGY quota status is unknown, and reset time is unknown. Do NOT call schedule or blindly auto-handback; call ask_question so the user can choose between handing back locally or cancelling/pausing manually.`
              : exhaustedBehavior === "ask_user" || exhaustedBehavior === "wait_for_reset"
                ? hasKnownReset
                  ? `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=${resetText}; resume_wait_sec=${computedWaitSec}; policy=${exhaustedBehavior}) | No eligible Codex standby remains. Call ask_question so the user can choose between handing back to Antigravity locally, waiting and auto-resuming via schedule once resets_at+60s passes, or cancelling.`
                  : `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=unknown; policy=${exhaustedBehavior}) | No eligible Codex standby remains and reset time is unknown. Do NOT call schedule; call ask_question so the user can choose between handing back locally or cancelling/pausing manually.`
                : `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=${resetText}; policy=auto_handback; solo_antigravity_mode=true) | No eligible Codex standby remains and AGY is confirmed usable. Take over purely in Antigravity solo mode (skip blind dual-plan collision, Codex task delegation, and codex-review; complete tasks locally with Antigravity alone) until 5h quota resets. Re-check via ${MCP_TOOLS.CODEX_LIST_MODELS} after resets_at to resume.`
      : "";
  const agyLine = buildAgyAlertLine(agyAlert);
  const decisionLines = quotaDecisionsCtrl.getContextLines(key);
  const decisionSuffix = decisionLines.length ? `\n${decisionLines.join("\n")}` : "";
  const sessionToolsText = `${MCP_TOOLS.CODEX_ROUTE}, ${MCP_TOOLS.CODEX_LIST_MODELS}, ${MCP_TOOLS.CODEX_ASK}, ${MCP_TOOLS.CODEX_RUN_TASK}, ${MCP_TOOLS.CODEX_START_TASK}, ${MCP_TOOLS.CODEX_DISPATCH_WAVE}, ${MCP_TOOLS.CODEX_REVIEW}, ${MCP_TOOLS.CODEX_GENERATE_IMAGE}, ${MCP_TOOLS.OPEN_STATUS}, ${MCP_TOOLS.RESOLVE_QUOTA_DECISION}, and ${MCP_TOOLS.BUILD_DECISION_CARD}`;
  if (!p.codex_enabled && (p.has_session_override || opts.includeDisableAck)) {
    const ackClause =
      opts.includeDisableAck && !key.startsWith("conv-")
        ? ` Call ${MCP_TOOLS.OPEN_STATUS}(session_key="${key}") once at the start of this turn (lightweight local sync, never launches codex.exe) to acknowledge disabling Codex and clear this notice.`
        : "";
    const disabledGuidance = agyExhausted
      ? `This conversation has disabled Codex and AGY Gemini is exhausted.${ackClause} Follow the agy_quota directive above instead of running locally on Gemini. If you call ${MCP_TOOLS.CODEX_ROUTE}, ${MCP_TOOLS.CODEX_LIST_MODELS}, ${MCP_TOOLS.OPEN_STATUS}, or ${MCP_TOOLS.RESOLVE_QUOTA_DECISION}, pass session_key="${key}".`
      : `This conversation has disabled Codex.${ackClause} Do NOT call any Codex execution tools; complete tasks locally on Antigravity (subject to any agy_quota directive above). If you call ${MCP_TOOLS.CODEX_ROUTE}, ${MCP_TOOLS.CODEX_LIST_MODELS}, ${MCP_TOOLS.OPEN_STATUS}, or ${MCP_TOOLS.RESOLVE_QUOTA_DECISION}, pass session_key="${key}".`;
    return [
      `[Codex Session Config | session_key=${key}]`,
      `codex_enabled=false | ${routeClause} | exhausted_behavior=${exhaustedBehavior}${agyLine}${decisionSuffix}`,
      disabledGuidance,
    ].join("\n");
  }
  if (!p.has_session_override) {
    return [
      `[Codex Session Config | session_key=${key}]`,
      `prefs_scope=global | ${routeClause} | exhausted_behavior=${exhaustedBehavior}${guardLine}${agyLine}${decisionSuffix}`,
      `This conversation follows AGY-Codex Hub global defaults. Call ${MCP_TOOLS.CODEX_ROUTE}(session_key="${key}", ...) for instant v3 routing. Always pass session_key="${key}" to ${sessionToolsText} in this conversation.`,
    ].join("\n");
  }
  const modelSummary =
    p.mode === "manual"
      ? `mode=manual | model=${p.manual_model || "gpt-6.2-sol"} | effort=${p.manual_reasoning_effort || "medium"}`
      : `mode=auto | primary=${p.auto_primary_model} | review=${p.auto_review_model || "same"} | stages(plan=${p.auto_effort_by_stage.plan}, execute=${p.auto_effort_by_stage.execute}, review=${p.auto_effort_by_stage.review})`;
  const noteLine = p.orchestration_note ? `\nnote=${p.orchestration_note}` : "";
  return [
    `[Codex Session Config | session_key=${key}]`,
    `codex_enabled=true | ${routeClause} | exhausted_behavior=${exhaustedBehavior} | ${modelSummary}${guardLine}${agyLine}${decisionSuffix}${noteLine}`,
    `Always pass session_key="${key}" to ${sessionToolsText} in this conversation.`,
  ].join("\n");
}

async function syncConversationContext(p: UserPrefsPayload): Promise<boolean> {
  contextSyncPendingPrefs = p;
  if (contextSyncInFlight) return true;
  contextSyncInFlight = true;
  let ok = true;
  try {
    while (contextSyncPendingPrefs) {
      const nextPrefs = contextSyncPendingPrefs;
      contextSyncPendingPrefs = null;
      try {
        const key = hostBoundSessionKey;
        const agyAlert = agyCtrl.getCollapsedAlert();
        const hasCodexGuardPaused = Boolean(nextPrefs.codex_enabled && quotaData?.quota_guard?.paused);
        const hasQuotaDecisions = Boolean(key && quotaDecisionsCtrl.getContextLines(key).length > 0);
        const decision = decideModelContextAction({
          hostBoundSessionKey: key,
          prefs: nextPrefs,
          pendingConfigSync,
          hasAgyAlert: Boolean(agyAlert),
          hasCodexGuardPaused,
          hasQuotaDecisions,
          codexQuotaUnavailable: isSidebarCodexQuotaUnavailable(),
        });

        if (decision.kind === "skip_stale") {
          continue;
        }

        // Prune satisfied or reverted pending config notice on the matching permanent key.
        if (
          key &&
          !key.startsWith("conv-") &&
          pendingConfigSync?.sessionKey === key &&
          (decision.kind !== "attach" || decision.reason !== "pending_config")
        ) {
          pendingConfigSync = null;
        }

        const caps = app.getHostCapabilities();
        if (!caps?.updateModelContext) {
          if (decision.kind === "attach" || (lastSyncedContextSig !== "" && lastSyncedContextSig !== "empty")) {
            ok = false;
          }
          continue;
        }

        if (decision.kind === "attach") {
          const label =
            decision.reason === "quota_alert"
              ? t("sbQuotaContextLabel")
              : t("sbSessionContextLabel");
          const text = decision.key
            ? buildModelContextText(decision.key, nextPrefs, {
                includeDisableAck: decision.reason === "pending_config" && !nextPrefs.codex_enabled,
              })
            : agyAlert
              ? buildUnboundAgyAlertText(agyAlert)
              : "";
          if (!text) {
            continue;
          }
          const nextSig = `${decision.reason}:${label}:${text}`;
          if (nextSig !== lastSyncedContextSig) {
            await app.updateModelContext({
              content: [
                {
                  type: "text",
                  text,
                  _meta: { "com.google.antigravity/ui": { label } },
                } as any,
              ],
            });
            lastSyncedContextSig = nextSig;
            lastSyncedContextKey = decision.key;
          }
          continue;
        }

        if (lastSyncedContextSig !== "empty") {
          await app.updateModelContext({ content: [] });
          lastSyncedContextSig = "empty";
          lastSyncedContextKey = "";
        }
      } catch {
        ok = false;
      }
    }
    return ok;
  } finally {
    contextSyncInFlight = false;
  }
}

function normalizePrefs(raw: Partial<UserPrefsPayload> | null | undefined): UserPrefsPayload {
  const src = raw || {};
  const stg = src.auto_effort_by_stage;
  return {
    codex_enabled: Boolean(src.codex_enabled),
    default_profile: normalizeDefaultProfile(src.default_profile),
    execution_bias: normalizeExecutionBias(src.execution_bias),
    default_autonomy: normalizeAutonomyLevel(src.default_autonomy),
    quota_elasticity: normalizeQuotaElasticity(src.quota_elasticity),
    mode: src.mode === "manual" ? "manual" : "auto",
    manual_model: src.manual_model ?? DEFAULT_PREFS.manual_model,
    manual_reasoning_effort: src.manual_reasoning_effort ?? DEFAULT_PREFS.manual_reasoning_effort,
    auto_primary_model: src.auto_primary_model || DEFAULT_PREFS.auto_primary_model,
    auto_review_model: src.auto_review_model ?? "",
    auto_effort_by_stage: {
      plan: stg?.plan || DEFAULT_PREFS.auto_effort_by_stage.plan,
      execute: stg?.execute || DEFAULT_PREFS.auto_effort_by_stage.execute,
      review: stg?.review || DEFAULT_PREFS.auto_effort_by_stage.review,
    },
    block_high_cost_models: src.block_high_cost_models ?? true,
    sidebar_default_view: src.sidebar_default_view === "session" ? "session" : "all",
    quota_guard_5h_min_remaining_percent: Number(src.quota_guard_5h_min_remaining_percent ?? 5),
    quota_exhausted_behavior: normalizeExhaustedBehavior(src.quota_exhausted_behavior),
    handback_wrapup_owner: normalizeWrapupOwner(src.handback_wrapup_owner),
    codex_wrapup_reserve_percent: normalizeWrapupReservePct(src.codex_wrapup_reserve_percent),
    global_codex_enabled: typeof src.global_codex_enabled === "boolean" ? src.global_codex_enabled : undefined,
    global_quota_exhausted_behavior:
      src.global_quota_exhausted_behavior === "ask_user" ||
      src.global_quota_exhausted_behavior === "wait_for_reset" ||
      src.global_quota_exhausted_behavior === "auto_handback"
        ? src.global_quota_exhausted_behavior
        : undefined,
    tibo_monitor_enabled: src.tibo_monitor_enabled !== false,
    account_rotation_enabled: src.account_rotation_enabled !== false,
    account_proactive_earliest_reset: Boolean(src.account_proactive_earliest_reset),
    orchestration_note: src.orchestration_note ?? "",
    reset_credit_policy: normalizeResetCreditPolicy(src.reset_credit_policy),
    routing_policy: src.routing_policy ?? prefsData?.routing_policy,
    prefs_scope: src.prefs_scope === "session" ? "session" : "global",
    session_key: src.session_key ?? null,
    has_session_override: Boolean(src.has_session_override),
    session_override_count: Number(src.session_override_count ?? 0),
  };
}

function shortModelName(modelId?: string | null): string {
  const raw = (modelId || "gpt-6.2-sol").trim();
  return raw.replace(/^gpt-/i, "");
}

function phaseColor(phase: OrbState): string {
  switch (phase) {
    case "coding":
    case "handed_back":
      return "var(--fg-info)";
    case "executing":
    case "waiting_reset":
      return "var(--fg-warn)";
    case "completed":
      return "var(--fg-ok)";
    case "failed":
      return "var(--fg-err)";
    case "connecting":
    case "thinking":
      return "var(--fg-accent)";
    default:
      return "var(--fg-muted)";
  }
}

function phaseBadgeLabel(phase: OrbState): string {
  switch (phase) {
    case "connecting":
      return t("phaseConnecting");
    case "thinking":
      return t("phaseThinking");
    case "coding":
      return t("phaseCoding");
    case "executing":
      return t("phaseExecuting");
    case "completed":
      return t("phaseCompleted");
    case "handed_back":
      return t("phaseHandedBack");
    case "waiting_reset":
      return t("phaseWaitingReset");
    case "failed":
      return t("phaseFailed");
    default:
      return t("phaseIdle");
  }
}

function phaseTitle(phase: OrbState, elapsed: string): string {
  switch (phase) {
    case "connecting":
      return t("orbWaiting", { time: elapsed });
    case "thinking":
      return t("orbThinking", { time: elapsed });
    case "coding":
      return t("orbCoding", { time: elapsed });
    case "executing":
      return t("orbExecuting", { time: elapsed });
    case "completed":
      return t("orbCompleted");
    case "handed_back":
      return t("orbHandedBack");
    case "waiting_reset":
      return t("orbWaitingReset");
    case "failed":
      return t("orbFailed");
    default:
      return t("orbIdle");
  }
}

function miniRingSvg(remPct: number, tone: string): string {
  const r = 5.2;
  const c = 2 * Math.PI * r;
  const clamped = Math.max(0, Math.min(100, remPct));
  const dash = (clamped / 100) * c;
  return `<svg class="mini-ring" viewBox="0 0 14 14" aria-hidden="true">
    <circle cx="7" cy="7" r="${r}" fill="none" stroke="var(--fg-border-strong)" stroke-width="1.8" />
    <circle cx="7" cy="7" r="${r}" fill="none" stroke="${tone}" stroke-width="1.8"
      stroke-dasharray="${dash.toFixed(2)} ${c.toFixed(2)}" stroke-linecap="round" transform="rotate(-90 7 7)" />
  </svg>`;
}

function quotaTone(usedPct: number): { color: string; cls: string; pillCls: string } {
  if (usedPct >= 90) return { color: "var(--fg-err)", cls: "q-err", pillCls: "is-err" };
  if (usedPct >= 75) return { color: "var(--fg-warn)", cls: "q-warn", pillCls: "is-warn" };
  return { color: "var(--fg-ok)", cls: "q-ok", pillCls: "" };
}

function formatResetTime(resetsAt?: number | null, isShortWindow = false): string {
  if (!resetsAt) return "";
  const nowSec = Math.floor(Date.now() / 1000);
  const diff = Math.max(0, resetsAt - nowSec);
  if (isShortWindow || diff < 48 * 3600) {
    const h = Math.floor(diff / 3600);
    const m = Math.floor((diff % 3600) / 60);
    const span = h > 0 ? `${h}h ${m}m` : `${m}m`;
    return t("quotaResetIn", { time: span });
  }
  const d = new Date(resetsAt * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return t("quotaResetAt", { time: `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}` });
}

function getModelOptions(): { id: string; label: string; efforts: string[] }[] {
  const seen = new Set<string>();
  const opts: { id: string; label: string; efforts: string[] }[] = [];
  for (const m of modelList) {
    seen.add(m.id);
    const highCost = m.id.toLowerCase().includes("astra") ? ` (${t("sbHighCostTag")})` : "";
    opts.push({
      id: m.id,
      label: `${m.id}${highCost}`,
      efforts: m.supported_reasoning_efforts?.length ? m.supported_reasoning_efforts : DEFAULT_EFFORTS,
    });
  }
  for (const fallback of [
    prefsData.auto_primary_model,
    prefsData.auto_review_model,
    prefsData.manual_model,
    "gpt-6.2-sol",
    "gpt-6.2-astra",
  ]) {
    if (fallback && !seen.has(fallback)) {
      seen.add(fallback);
      const highCost = fallback.toLowerCase().includes("astra") ? ` (${t("sbHighCostTag")})` : "";
      opts.push({ id: fallback, label: `${fallback}${highCost}`, efforts: DEFAULT_EFFORTS });
    }
  }
  return opts;
}

function getSupportedEfforts(modelId?: string | null): string[] {
  const found = modelList.find((m) => m.id === modelId);
  return found?.supported_reasoning_efforts?.length ? found.supported_reasoning_efforts : DEFAULT_EFFORTS;
}

function hasUnsavedModelChanges(): boolean {
  if (!prefsLoaded) return false;
  const draftWrapupOwner = normalizeWrapupOwner(draftPrefs.handback_wrapup_owner);
  const savedWrapupOwner = normalizeWrapupOwner(prefsData.handback_wrapup_owner);
  const draftEl = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
  const savedEl = normalizeQuotaElasticity(prefsData.quota_elasticity);
  if (
    normalizeDefaultProfile(draftPrefs.default_profile) !== normalizeDefaultProfile(prefsData.default_profile) ||
    normalizeExecutionBias(draftPrefs.execution_bias) !== normalizeExecutionBias(prefsData.execution_bias) ||
    normalizeAutonomyLevel(draftPrefs.default_autonomy) !== normalizeAutonomyLevel(prefsData.default_autonomy) ||
    draftEl.enabled !== savedEl.enabled ||
    draftEl.mode !== savedEl.mode ||
    (draftPrefs.quota_exhausted_behavior || "auto_handback") !== (prefsData.quota_exhausted_behavior || "auto_handback") ||
    draftWrapupOwner !== savedWrapupOwner ||
    (draftWrapupOwner === "codex" &&
      normalizeWrapupReservePct(draftPrefs.codex_wrapup_reserve_percent) !==
        normalizeWrapupReservePct(prefsData.codex_wrapup_reserve_percent)) ||
    draftPrefs.mode !== prefsData.mode
  ) {
    return true;
  }
  if (draftPrefs.mode === "manual") {
    return (
      (draftPrefs.manual_model || "gpt-6.2-sol") !== (prefsData.manual_model || "gpt-6.2-sol") ||
      (draftPrefs.manual_reasoning_effort || "medium") !== (prefsData.manual_reasoning_effort || "medium")
    );
  }
  return (
    draftPrefs.auto_primary_model !== prefsData.auto_primary_model ||
    (draftPrefs.auto_review_model || "") !== (prefsData.auto_review_model || "") ||
    draftPrefs.auto_effort_by_stage.plan !== prefsData.auto_effort_by_stage.plan ||
    draftPrefs.auto_effort_by_stage.execute !== prefsData.auto_effort_by_stage.execute ||
    draftPrefs.auto_effort_by_stage.review !== prefsData.auto_effort_by_stage.review ||
    Boolean(draftPrefs.block_high_cost_models) !== Boolean(prefsData.block_high_cost_models) ||
    (draftPrefs.orchestration_note || "").trim() !== (prefsData.orchestration_note || "").trim()
  );
}

function hasUnsavedQuotaChanges(): boolean {
  if (!prefsLoaded) return false;
  return (
    (draftPrefs.tibo_monitor_enabled !== false) !== (prefsData.tibo_monitor_enabled !== false) ||
    JSON.stringify(draftPrefs.reset_credit_policy) !== JSON.stringify(prefsData.reset_credit_policy)
  );
}

function hasActiveDrawerUnsavedChanges(): boolean {
  if (activeDrawer === "model") return hasUnsavedModelChanges();
  if (activeDrawer === "quota") return hasUnsavedQuotaChanges();
  return false;
}

async function confirmDiscardSidebarChanges(): Promise<boolean> {
  syncDraftFromDom();
  if (!hasActiveDrawerUnsavedChanges()) return true;
  return confirmDialog({
    title: t("sbLeaveDrawerConfirmTitle"),
    message: t("sbLeaveDrawerConfirmMsg"),
    confirmLabel: t("sbLeaveDrawerConfirmYes"),
    cancelLabel: t("sbConfirmNo"),
    tone: "danger",
  });
}

function renderEffectiveStatusBar(): void {
  const host = document.getElementById("sb-status-bar-host");
  if (!host) return;
  const isCustom = Boolean(prefsData.has_session_override);
  const quotaUnavailable = isSidebarCodexQuotaUnavailable();
  const quotaUnavailableChip = quotaUnavailable
    ? `<span class="sb-chip sb-chip-switch is-muted"><span class="sb-chip-dot"></span>${escapeHtml(t("sbStatusSwitchQuotaUnavailable"))}</span>`
    : "";
  const customScopeChip = isCustom
    ? `<span class="sb-chip sb-chip-scope is-custom">${escapeHtml(t("sbSessionScopeCustom"))}</span>`
    : "";

  const isExhaustedMismatch =
    isCustom &&
    prefsData.global_quota_exhausted_behavior === "ask_user" &&
    prefsData.quota_exhausted_behavior === "auto_handback";
  const askChip =
    prefsData.quota_exhausted_behavior === "ask_user"
      ? `<span class="sb-chip sb-chip-secondary is-exhausted-ask">${escapeHtml(t("sbExhaustedAskChip"))}</span>`
      : prefsData.quota_exhausted_behavior === "wait_for_reset"
        ? `<span class="sb-chip sb-chip-secondary is-exhausted-wait">${escapeHtml(t("sbExhaustedWaitChip"))}</span>`
        : isExhaustedMismatch
          ? `<span class="sb-chip is-warn">${escapeHtml(t("sbExhaustedMismatchChip"))}</span>`
          : "";
  const savedBias = normalizeExecutionBias(prefsData.execution_bias);
  const savedProf = normalizeDefaultProfile(prefsData.default_profile);
  const stratLabel =
    savedProf !== "auto"
      ? savedProf
      : savedBias === "codex_heavy"
        ? t("sbBiasCodexHeavy")
        : savedBias === "agy_heavy"
          ? t("sbBiasAgyHeavy")
          : t("sbBiasNative");
  const stratToneCls = savedBias === "codex_heavy" ? "is-strat-codex" : "is-strat-balanced";
  const isManualMode = prefsData.mode === "manual";
  const modeLabel = isManualMode ? t("sbModeManual") : t("sbModeAuto");
  const modeToneCls = isManualMode ? "is-mode-manual" : "is-mode-auto";
  const activeWaves = snapshot?.active_waves || [];
  const waveChip = activeWaves.length
    ? `<span class="sb-chip is-strat-codex">Wave ${activeWaves[0].aggregated.completed_count}/${activeWaves[0].aggregated.total_count}</span>`
    : "";
  const detailChips = quotaUnavailable
    ? askChip
    : `
      <span class="sb-chip sb-chip-strat ${stratToneCls}">${escapeHtml(stratLabel)}</span>
      <span class="sb-chip sb-chip-tier ${modeToneCls}">${escapeHtml(modeLabel)}</span>
      ${waveChip}
      ${askChip}`;
  const hasDirty = activeDrawer === "model" && hasUnsavedModelChanges();
  const dirtyChip = hasDirty
    ? `<span class="sb-chip is-dirty">${escapeHtml(t("sbUnsavedBadge"))}</span>`
    : "";

  const actionLabel = activeDrawer === "model" ? t("sbGroupActionClose") : t("sbGroupActionManage");
  setElementHtmlIfChanged(
    host,
    `<button type="button" class="sb-group-bar ${activeDrawer === "model" ? "is-open" : ""}${hasDirty ? " has-dirty" : ""}" data-drawer="model" title="${escapeHtml(t("sbModelDrawerTitle"))}">
    <span class="sb-group-main">
      <span class="sb-group-label">${escapeHtml(t("sbStatusPrefix"))}</span>
      ${quotaUnavailableChip}
      ${dirtyChip}
      ${customScopeChip}
      ${detailChips}
    </span>
    <span class="sb-group-action">${escapeHtml(actionLabel)}</span>
  </button>`,
  );
}

function getMatchedLiveCodexQuota(): QuotaPayload | null {
  const liveQ = quotaData?.available ? quotaData : null;
  if (!liveQ) return null;
  const activeAcc = accountPoolData?.accounts?.find((a) => a.is_active) || null;
  if (!activeAcc) return liveQ;
  const liveQuotaAccId =
    typeof liveQ.account_id === "string" && liveQ.account_id.trim()
      ? liveQ.account_id.trim()
      : null;
  return liveQuotaAccId && liveQuotaAccId === activeAcc.id ? liveQ : null;
}

function isCodexWindowResetStale(resetsAt: number | null | undefined, fetchedAt: number | null | undefined): boolean {
  if (typeof resetsAt !== "number" || !Number.isFinite(resetsAt) || resetsAt <= 0) return false;
  const nowSec = Date.now() / 1000;
  if (resetsAt > nowSec) return false;
  return typeof fetchedAt !== "number" || !Number.isFinite(fetchedAt) || fetchedAt < resetsAt;
}

function renderAccountTopBar(): void {
  const host = document.getElementById("sb-account-bar-host");
  if (!host) return;
  const activeAcc = accountPoolData?.accounts?.find((a) => a.is_active) || null;
  const displayAcc = activeAcc || accountPoolData?.accounts?.[0] || null;
  const label =
    (displayAcc?.id === "default" && displayAcc?.email) ||
    displayAcc?.email ||
    displayAcc?.label ||
    accountPoolData?.active_account_label ||
    "Default (~/.codex)";
  const matchedLiveQ = getMatchedLiveCodexQuota();
  const plan = matchedLiveQ?.plan_type || activeAcc?.plan_type || null;
  const p5h = matchedLiveQ?.primary ? matchedLiveQ.primary.remaining_percent : (activeAcc?.primary_remaining_percent ?? null);
  const p7d = matchedLiveQ?.secondary ? matchedLiveQ.secondary.remaining_percent : (activeAcc?.secondary_remaining_percent ?? null);
  const fetchedAt = matchedLiveQ?.fetched_at ?? activeAcc?.last_checked_at ?? null;
  const p5hReset = matchedLiveQ?.primary?.resets_at ?? activeAcc?.resets_at ?? null;
  const p7dReset = matchedLiveQ?.secondary?.resets_at ?? activeAcc?.secondary_resets_at ?? null;
  const autoOn = prefsData.account_rotation_enabled !== false;
  const autoStatus = accountPoolData?.auto_switch?.status;
  const autoBadge = autoOn
    ? autoStatus === "cooldown"
      ? { label: t("agyAutoStatusCooldown"), cls: "is-warn" }
      : { label: t("codexAutoChipShort"), cls: "is-ok" }
    : null;
  const extraParts: string[] = [];
  let codexAlertTone: "warn" | "err" | null = null;
  const credits = matchedLiveQ ? (matchedLiveQ.reset_credits_available ?? 0) : null;
  const guardPausedFresh =
    Boolean(prefsData.codex_enabled && matchedLiveQ?.quota_guard?.active && matchedLiveQ?.quota_guard?.paused) &&
    !isCodexWindowResetStale(matchedLiveQ?.quota_guard?.resets_at, matchedLiveQ?.fetched_at);
  if (guardPausedFresh) {
    codexAlertTone = "err";
    extraParts.push(
      `<span class="sb-chip is-err" title="${escapeHtml(matchedLiveQ?.quota_guard?.message || "")}">${escapeHtml(t("sbQuotaGuardPausedChip"))}</span>`,
    );
  } else if (prefsData.codex_enabled) {
    const low5hFresh = typeof p5h === "number" && p5h <= 15 && !isCodexWindowResetStale(p5hReset, fetchedAt);
    const low7dFresh = typeof p7d === "number" && p7d <= 15 && !isCodexWindowResetStale(p7dReset, fetchedAt);
    if (low5hFresh || low7dFresh) {
      const exhausted = (low5hFresh && p5h <= 0) || (low7dFresh && p7d <= 0);
      codexAlertTone = exhausted ? "err" : "warn";
      extraParts.push(
        `<span class="sb-chip ${exhausted ? "is-err" : "is-warn"}">${escapeHtml(exhausted ? t("quotaExhaustedShortChip") : t("quotaLowShortChip"))}</span>`,
      );
    }
  }
  const codexDrawerOpen = activeDrawer === "accounts" || activeDrawer === "quota";
  const creditsHint = typeof credits === "number" ? ` · ${t("sbPillCredits", { n: credits })}` : "";
  setElementHtmlIfChanged(
    host,
    renderAccountSummaryBar({
      drawerId: "accounts",
      isOpen: codexDrawerOpen,
      title: `${t("sbAccountDrawerTitle")} · ${t("sbResetCreditDrawerTitle")}${creditsHint}`,
      groupLabel: t("sbAccountGroupLabel"),
      available: true,
      unavailableText: t("sbAgyUnavailableShort"),
      emptyText: t("sbAgyNoActive"),
      accountLabel: label,
      planBadge: plan,
      pct5h: typeof p5h === "number" ? p5h : null,
      pct7d: typeof p7d === "number" ? p7d : null,
      autoBadge,
      extraChipsHtml: extraParts.join(""),
      alertTone: codexAlertTone,
      actionLabel: codexDrawerOpen ? t("sbGroupActionClose") : t("sbGroupActionManage"),
    }),
  );
}

function renderAgyTopBar(): void {
  const host = document.getElementById("sb-agy-bar-host");
  if (!host) return;
  const sum = agyCtrl.getTopBarSummary();
  const alert = agyCtrl.getCollapsedAlert();
  const autoChip = sum.autoBadge
    ? sum.autoBadge.cls === "is-ok"
      ? { label: t("codexAutoChipShort"), cls: "is-ok" }
      : sum.autoBadge
    : null;
  const agyExtraHtml = alert
    ? `<span class="sb-chip ${alert.severity === "err" ? "is-err" : "is-warn"}">${escapeHtml(alert.severity === "err" ? t("quotaExhaustedShortChip") : t("quotaLowShortChip"))}</span>`
    : "";
  setElementHtmlIfChanged(
    host,
    renderAccountSummaryBar({
      drawerId: "agy",
      isOpen: activeDrawer === "agy",
      title: t("sbAgyDrawerTitle"),
      groupLabel: t("sbAgyGroupLabel"),
      available: sum.available,
      unavailableText: t("sbAgyUnavailableShort"),
      emptyText: t("sbAgyNoActive"),
      accountLabel: sum.activeEmail,
      planBadge: sum.tierLabel,
      pct5h: sum.gemini5hPct,
      pct7d: sum.geminiWeeklyPct,
      autoBadge: autoChip,
      extraChipsHtml: agyExtraHtml,
      alertTone: alert ? alert.severity : null,
      actionLabel: activeDrawer === "agy" ? t("sbGroupActionClose") : t("sbGroupActionManage"),
    }),
  );
}

function renderAgyCollapsedAlertBanner(): void {
  const host = document.getElementById("sb-agy-alert-host");
  if (!host) return;
  if (activeDrawer === "agy") {
    setElementHtmlIfChanged(host, "");
    return;
  }
  const alert = agyCtrl.getCollapsedAlert();
  if (!alert) {
    setElementHtmlIfChanged(host, "");
    return;
  }
  const isErr = alert.severity === "err";
  const title = isErr ? t("agyCollapsedExhaustedTitle") : t("agyCollapsedLowTitle");
  const metrics = t("agyCollapsedMetrics", {
    h5: alert.h5 === null ? "—" : `${alert.h5}%`,
    w7: alert.w7 === null ? "—" : `${alert.w7}%`,
  });
  setElementHtmlIfChanged(
    host,
    `<div class="sb-agy-alert ${isErr ? "is-err" : ""}" role="status">
    <div class="sb-agy-alert-head">
      <span class="sb-agy-alert-title">${ICONS.bolt}<span>${escapeHtml(title)}</span></span>
      <span class="sb-agy-alert-meta mono tabular">${escapeHtml(metrics)}</span>
    </div>
    <div class="sb-agy-alert-actions">
      <button type="button" class="btn btn-subtle" id="sb-agy-alert-open">${escapeHtml(t("agyCollapsedOpenBtn"))}</button>
    </div>
  </div>`,
  );
}

function renderTopCodexToggle(): void {
  const host = document.getElementById("sb-codex-toggle-host");
  if (!host) return;
  const quotaUnavailable = isSidebarCodexQuotaUnavailable();
  const isEnabled = prefsData.codex_enabled === true && !quotaUnavailable;
  const busy = Boolean(inFlightSessionSave);
  const boundLabel = getBoundSessionDisplayLabel();
  const baseTitle = quotaUnavailable
    ? t("sbTopCodexToggleQuotaUnavailableTitle")
    : isEnabled
      ? t("sbTopCodexToggleOnTitle")
      : !currentSessionKey
        ? t("sbTopCodexToggleUnboundTitle")
        : t("sbTopCodexToggleOffTitle");
  const title = !quotaUnavailable && boundLabel
    ? `${t("sbTopCodexToggleBoundPrefix", { title: boundLabel })} · ${baseTitle}`
    : baseTitle;
  setElementHtmlIfChanged(
    host,
    `<button type="button" role="switch" id="sb-codex-toggle" class="sb-codex-toggle ${isEnabled ? "is-on" : ""}" aria-checked="${isEnabled}" data-quota-unavailable="${quotaUnavailable ? "1" : "0"}" title="${escapeHtml(title)}" ${busy ? "disabled" : ""}>
    <span>${escapeHtml(t("sbTopCodexToggleLabel"))}</span>
    <span class="sb-codex-track" aria-hidden="true"><span class="sb-codex-thumb"></span></span>
  </button>`,
  );
}

function renderHeaderPills(): void {
  renderTopCodexToggle();
  renderAgyTopBar();
  renderAccountTopBar();
  renderEffectiveStatusBar();
  renderAgyCollapsedAlertBanner();
  renderQuotaGuardBanner();
}

function renderQuotaGuardBanner(): void {
  const host = document.getElementById("sb-quota-guard-host");
  if (!host) return;
  const matchedLiveQ = getMatchedLiveCodexQuota();
  const g = matchedLiveQ?.quota_guard;
  if (!prefsData.codex_enabled || !g || !g.active || isCodexWindowResetStale(g.resets_at, matchedLiveQ?.fetched_at)) {
    setElementHtmlIfChanged(host, "");
    return;
  }
  if (g.paused) {
    const resetLabel = formatResetTime(g.resets_at, true) || g.resets_at_iso || "—";
    const disp = g.disposition;
    const waitingRotation = Boolean(g.can_rotate || disp?.action_required === "wait_rotation");
    const askUser = disp?.action_required === "ask_user_choice";
    const text = waitingRotation
      ? t("sbQuotaGuardRotateReady", { pct: g.threshold_percent ?? 5, next: g.next_available_account || "standby" })
      : askUser
        ? t("sbQuotaGuardAskUserBanner", {
            rem: formatQuotaPct(g.primary_remaining_percent ?? 0),
            pct: g.threshold_percent ?? 5,
            reset: resetLabel,
          })
        : t("sbQuotaGuardPausedBanner", {
            rem: formatQuotaPct(g.primary_remaining_percent ?? 0),
            pct: g.threshold_percent ?? 5,
            reset: resetLabel,
          });
    setElementHtmlIfChanged(
      host,
      `<div class="guard-banner is-paused" role="status">
      <span class="sb-chip-dot" style="margin-top:5px;color:var(--fg-err);"></span>
      <span>${escapeHtml(text)}</span>
    </div>`,
    );
    return;
  }
  setElementHtmlIfChanged(host, "");
}

function renderTiboAlertBanner(): void {
  const host = document.getElementById("sb-tibo-alert-host");
  if (!host) return;
  if (!tiboData?.enabled || !tiboData.has_alert) {
    setElementHtmlIfChanged(host, "");
    return;
  }
  const cards: string[] = [];
  const plan = tiboData.active_plan;
  if (plan && !plan.dismissed && plan.scheduled_at && plan.scheduled_at > Date.now() / 1000) {
    const dtStr = formatShortDateTime(plan.scheduled_at);
    const eta = formatCountdownShort(plan.scheduled_at);
    const timeLine =
      plan.time_precision === "approximate"
        ? t("tiboAlertTimeApprox", { time: dtStr, eta })
        : t("tiboAlertTimeExact", { time: dtStr, eta });
    const age = formatRelativeAge(plan.published_at);
    cards.push(`<div class="sb-tibo-alert" role="status">
      <div class="sb-tibo-head">
        <span class="sb-tibo-tag">${ICONS.bell}<span>${escapeHtml(t("tiboAlertTag"))}</span></span>
        ${age ? `<span class="sb-tibo-age mono tabular">${escapeHtml(age)}</span>` : ""}
      </div>
      <div class="sb-tibo-time mono tabular">${escapeHtml(timeLine)}</div>
      <div class="sb-tibo-hint">${escapeHtml(t("tiboAlertConsumeHint"))}</div>
      <div class="sb-tibo-text">${escapeHtml(plan.text)}</div>
      <div class="sb-tibo-actions">
        <button type="button" class="btn btn-primary" data-open-url="${escapeHtml(plan.url)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboOpenPost"))}</span></button>
        <button type="button" class="btn btn-subtle" data-tibo-dismiss="${escapeHtml(plan.id)}">${escapeHtml(t("tiboDismiss"))}</button>
      </div>
    </div>`);
  }

  const inferred = tiboData.inferred_reset;
  if (inferred && !inferred.dismissed) {
    const detStr = formatShortDateTime(inferred.detected_at);
    const age = formatRelativeAge(inferred.detected_at);
    const timeLine = t("tiboInferredTimeLine", {
      time: detStr,
      account: inferred.account_label || inferred.account_id,
    });
    const detail = t("tiboInferredDetail", {
      hours: inferred.hours_before_normal_reset,
      prev: inferred.prev_weekly_remaining_percent,
      curr: inferred.curr_weekly_remaining_percent,
    });
    cards.push(`<div class="sb-tibo-alert is-inferred" role="status">
      <div class="sb-tibo-head">
        <span class="sb-tibo-tag">${ICONS.bell}<span>${escapeHtml(t("tiboInferredAlertTag"))}</span></span>
        ${age ? `<span class="sb-tibo-age mono tabular">${escapeHtml(age)}</span>` : ""}
      </div>
      <div class="sb-tibo-time mono tabular">${escapeHtml(timeLine)}</div>
      <div class="sb-tibo-hint">${escapeHtml(detail)}</div>
      <div class="sb-tibo-actions">
        <button type="button" class="btn btn-subtle" data-tibo-dismiss="${escapeHtml(inferred.id)}">${escapeHtml(t("tiboDismiss"))}</button>
      </div>
    </div>`);
  }

  setElementHtmlIfChanged(host, cards.length ? `<div class="sb-tibo-stack">${cards.join("")}</div>` : "");
}

function renderDrawer(): void {
  const host = document.getElementById("sb-drawer-host");
  if (!host) return;
  const prevScrollEl = host.querySelector<HTMLElement>(".sb-drawer-scroll");
  if (prevScrollEl?.dataset.drawerScroll) {
    drawerScrollTop[prevScrollEl.dataset.drawerScroll] = prevScrollEl.scrollTop;
  }
  document.getElementById("sb-card")?.classList.toggle("is-drawer-open", Boolean(activeDrawer));
  if (activeDrawer !== "agy") {
    agyCtrl.mount(null);
  }
  if (!activeDrawer) {
    host.innerHTML = "";
    return;
  }

  const restoreScroll = (key: string): void => {
    const nextScrollEl = host.querySelector<HTMLElement>(".sb-drawer-scroll");
    if (nextScrollEl && drawerScrollTop[key]) {
      nextScrollEl.scrollTop = drawerScrollTop[key];
    }
  };

  if (activeDrawer === "agy") {
    let agyHost = document.getElementById("sb-agy-drawer-host");
    if (!agyHost) {
      host.innerHTML = `<div class="sb-drawer"><div class="sb-drawer-scroll" data-drawer-scroll="agy" id="sb-agy-drawer-host"></div></div>`;
      agyHost = document.getElementById("sb-agy-drawer-host");
      agyCtrl.mount(agyHost);
      restoreScroll("agy");
    }
    return;
  }

  const renderCodexSubTabs = (activeTab: "accounts" | "quota"): string => `
    <div class="sb-seg" role="tablist" aria-label="${escapeHtml(t("sbAccountGroupLabel"))}">
      <button type="button" class="sb-seg-btn ${activeTab === "accounts" ? "is-active" : ""}" role="tab" aria-selected="${activeTab === "accounts"}" data-codex-tab="accounts">${escapeHtml(t("sbAccountDrawerTitle"))}</button>
      <button type="button" class="sb-seg-btn ${activeTab === "quota" ? "is-active" : ""}" role="tab" aria-selected="${activeTab === "quota"}" data-codex-tab="quota">${escapeHtml(t("sbResetCreditDrawerTitle"))}</button>
    </div>`;

  if (activeDrawer === "accounts") {
    host.innerHTML = `<div class="sb-drawer">
      <div class="sb-drawer-fixed">${renderCodexSubTabs("accounts")}</div>
      <div class="sb-drawer-scroll" data-drawer-scroll="accounts">
        ${renderAccountPoolPanel(accountPoolData, prefsData.account_rotation_enabled !== false, accountBusy, "sb", {
          activeQuota: quotaData,
          proactiveEarliestReset: prefsData.account_rotation_enabled !== false,
          bufferPct: Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5),
          autoDetailsOpen: codexAutoDetailsOpen,
          warmupDetailsOpen: codexWarmupDetailsOpen,
          warmupDraft: warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup),
          warmupSaving,
          warmupRunning,
          error: accountPoolError,
          loading: accountPoolLoading,
        })}
      </div>
    </div>`;
    restoreScroll("accounts");
    return;
  }

  if (activeDrawer === "quota") {
    const q = quotaData;
    pendingRedeemKey = loadPendingRedeemKey(q?.account_id || currentActiveCodexAccountId());
    if (confirmResetOpen && confirmRedeemAccountId && q?.account_id && confirmRedeemAccountId !== q.account_id) {
      confirmResetOpen = false;
      confirmRedeemAccountId = null;
    }
    const activeAcc = accountPoolData?.accounts?.find((a) => a.is_active) || accountPoolData?.accounts?.[0] || null;
    const activeAccountLabel =
      (activeAcc?.id === "default" && activeAcc?.email) ||
      activeAcc?.email ||
      activeAcc?.label ||
      accountPoolData?.active_account_label ||
      "";
    const credits = q?.reset_credits_available ?? 0;
    const pol = draftPrefs.reset_credit_policy;
    let bodyHtml = "";

    if (q?.mode === "api_key") {
      bodyHtml = `<div class="sb-desc">${escapeHtml(t("quotaApiKey"))}</div>`;
    } else if (!q?.available) {
      bodyHtml = `<div class="sb-desc">${escapeHtml(t("quotaUnavailable"))}</div>`;
    } else {
      const planBadge = q.plan_type ? `<span class="sb-badge">${escapeHtml(String(q.plan_type).toUpperCase())}</span>` : "";
      const availCards = (q.reset_credits || []).filter((c) => c.status === "available" || c.status === "unknown");
      const cardSelectHtml = availCards.length >= 2
        ? `<div class="sb-field">
            <label for="sb-credit-select">${escapeHtml(t("sbCreditSelectCard"))}</label>
            <select id="sb-credit-select" class="sb-select" data-credit-account="${escapeHtml(q.account_id || "")}">
              <option value="" ${!selectedCreditId ? "selected" : ""}>${escapeHtml(t("sbCreditAutoSelect"))}</option>
              ${availCards
                .map((c, idx) => `<option value="${escapeHtml(c.id)}" ${selectedCreditId === c.id ? "selected" : ""}>${escapeHtml(c.title || `${c.reset_type} #${idx + 1} (${c.id.slice(0, 8)})`)}</option>`)
                .join("")}
            </select>
          </div>`
        : "";
      const notExhaustedHtml = q.reset_eligible_hint === false
        ? `<div class="credit-hint-box">${escapeHtml(t("sbCreditNotExhaustedHint"))}</div>`
        : "";
      const pendingKeyHtml = pendingRedeemKey && !redeemingCredit
        ? `<div class="credit-hint-box" style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
            <span>${escapeHtml(t("sbCreditRetryPendingHint"))}</span>
            <button type="button" class="btn btn-subtle" id="sb-clear-pending-redeem" style="height:23px;padding:0 8px;font-size:var(--fg-fs-xs);flex:none;">${escapeHtml(t("sbCreditClearPending"))}</button>
          </div>`
        : "";
      const errorHtml = lastRedeemError
        ? `<div class="credit-error-box">${escapeHtml(lastRedeemError)}</div>`
        : "";
      const tiboOn = draftPrefs.tibo_monitor_enabled !== false;
      const creditDirty =
        prefsLoaded && JSON.stringify(pol) !== JSON.stringify(prefsData.reset_credit_policy);
      const tiboDirty = prefsLoaded && tiboOn !== (prefsData.tibo_monitor_enabled !== false);
      const quotaDirty = creditDirty || tiboDirty;
      const pendingTagHtml = `<span class="sb-pending-tag">${escapeHtml(t("orchPendingTag"))}</span>`;
      const tiboStatusLine = !tiboOn
        ? ""
        : tiboData?.checked_at
          ? `${t("tiboLastChecked", { time: formatRelativeAge(tiboData.checked_at) || "0s" })} · ${
              tiboData.active_plan && !tiboData.active_plan.dismissed
                ? t("tiboAlertTag")
                : tiboData.inferred_reset && !tiboData.inferred_reset.dismissed
                  ? t("tiboInferredAlertTag")
                  : tiboData.unconfirmed_plan
                    ? t("tiboUnconfirmedNotice")
                    : tiboData.ok
                      ? tiboData.scanned_recent_count
                        ? t("tiboScannedNoAlert", { n: tiboData.scanned_recent_count })
                        : t("tiboNoAlert")
                      : t("tiboFetchFailed")
            }`
          : t("tiboNoAlert");
      bodyHtml = `
        <div class="sb-credit-row">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${planBadge}
            <span class="sb-chip ${credits > 0 ? "is-warn" : "is-muted"} mono tabular">${escapeHtml(t("quotaCredits", { n: credits }))}</span>
          </div>
          <button type="button" class="btn btn-subtle" id="sb-open-redeem" ${(credits <= 0 && !pendingRedeemKey) || redeemingCredit ? "disabled" : ""}>
            <span>${escapeHtml(redeemingCredit ? t("sbUsingCredit") : t("sbUseResetCredit"))}</span>
          </button>
        </div>
        <div class="sb-desc">${escapeHtml(t("sbCreditScopeHint"))}</div>
        ${cardSelectHtml}
        ${notExhaustedHtml}
        ${pendingKeyHtml}
        ${errorHtml}
        ${
          confirmResetOpen
            ? `<div class="sb-confirm-bar">
                <span>${escapeHtml(t("sbUseResetConfirm"))}</span>
                <div class="sb-drawer-actions">
                  <button type="button" class="btn btn-danger" id="sb-confirm-redeem" ${redeemingCredit ? "disabled" : ""}>${escapeHtml(t("sbConfirmYes"))}</button>
                  <button type="button" class="btn btn-subtle" id="sb-cancel-redeem">${escapeHtml(t("sbConfirmNo"))}</button>
                </div>
              </div>`
            : ""
        }
        <section class="agy-auto-card ${creditDirty ? "is-dirty" : ""}">
          <div class="agy-auto-head">
            <div class="agy-auto-head-left">
              <span class="agy-auto-title">${escapeHtml(t("sbAutoCreditTitle"))}</span>
              <span class="agy-pill ${pol.allow_model_auto_use ? "is-ok" : ""}">${escapeHtml(pol.allow_model_auto_use ? t("codexWarmupOn") : t("codexWarmupOff"))}</span>
              ${creditDirty ? pendingTagHtml : ""}
            </div>
            <div class="agy-auto-head-right">
              <button type="button" class="agy-adv-btn ${sbAutoCreditDetailsOpen ? "is-open" : ""}" data-sb-auto-credit-details aria-expanded="${sbAutoCreditDetailsOpen}">
                <span>${escapeHtml(sbAutoCreditDetailsOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
                <span aria-hidden="true">${sbAutoCreditDetailsOpen ? "▴" : "▾"}</span>
              </button>
              <button type="button" class="agy-switch" role="switch" aria-checked="${pol.allow_model_auto_use}" aria-label="${escapeHtml(t("sbAutoCreditEnable"))}" data-sb-auto-credit-toggle>
                <span class="agy-switch-thumb"></span>
              </button>
            </div>
          </div>
          ${
            sbAutoCreditDetailsOpen
              ? `<div class="agy-adv-panel">
                  <div class="agy-toggle-desc">${escapeHtml(t("sbAutoCreditEnable"))}</div>
                  ${
                    pol.allow_model_auto_use
                      ? `<div class="sb-field sb-field-inline">
                          <label for="sb-cond-reserve">${escapeHtml(t("sbCondReserve"))}</label>
                          <input id="sb-cond-reserve" class="sb-input mono tabular" type="number" min="0" max="20" step="1" value="${pol.min_reset_credits_reserve}" />
                        </div>
                        <div class="sb-desc">${escapeHtml(t("sbAutoCreditOrHint"))}</div>
                        ${renderResetScenarioBuilder(pol.scenarios, "sb")}`
                      : ""
                  }
                </div>`
              : ""
          }
        </section>
        <section class="agy-auto-card ${tiboDirty ? "is-dirty" : ""}">
          <div class="agy-auto-head">
            <div class="agy-auto-head-left">
              <span class="agy-auto-title">${ICONS.bell}<span>${escapeHtml(t("tiboMonitorTitle"))}</span></span>
              ${tiboOn ? renderTiboSaysBadge(tiboData) : `<span class="agy-pill">${escapeHtml(t("codexWarmupOff"))}</span>`}
              ${tiboDirty ? pendingTagHtml : ""}
            </div>
            <div class="agy-auto-head-right">
              <button type="button" class="agy-adv-btn ${sbTiboDetailsOpen ? "is-open" : ""}" data-sb-tibo-details aria-expanded="${sbTiboDetailsOpen}">
                <span>${escapeHtml(sbTiboDetailsOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
                <span aria-hidden="true">${sbTiboDetailsOpen ? "▴" : "▾"}</span>
              </button>
              <button type="button" class="agy-switch" role="switch" aria-checked="${tiboOn}" aria-label="${escapeHtml(t("tiboMonitorEnable"))}" data-sb-tibo-toggle>
                <span class="agy-switch-thumb"></span>
              </button>
            </div>
          </div>
          ${
            sbTiboDetailsOpen
              ? `<div class="agy-adv-panel">
                  <div class="agy-toggle-desc">${escapeHtml(t("tiboMonitorEnable"))}</div>
                  ${
                    tiboOn
                      ? `${renderTiboInsightsCard(tiboData)}
                        ${tiboStatusLine ? `<div class="sb-desc">${escapeHtml(tiboStatusLine)}</div>` : ""}
                        <div style="display:flex;gap:6px;flex-wrap:wrap;">
                          <button type="button" class="btn btn-subtle" id="sb-tibo-check-now" ${tiboChecking ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("tiboCheckNow"))}</span></button>
                          <button type="button" class="btn btn-subtle" data-open-url="https://x.com/thsottiaux">${ICONS.externalLink}<span>${escapeHtml(t("tiboVisitProfile"))}</span></button>
                        </div>`
                      : ""
                  }
                </div>`
              : ""
          }
        </section>
        <div class="sb-form-foot" style="gap:6px;flex-wrap:wrap;">
          ${quotaDirty ? `<div class="sb-unsaved-hint">${escapeHtml(t("orchUnsavedSaveHint"))}</div>` : ""}
          ${quotaDirty ? `<button type="button" class="btn btn-subtle" id="sb-discard-credit-policy">${escapeHtml(t("orchDiscardBtn"))}</button>` : ""}
          <button type="button" class="btn btn-primary" id="sb-save-credit-policy" ${!prefsLoaded || prefsLoading || prefsLoadFailed ? "disabled" : ""}>${escapeHtml(t("sbSavePolicy"))}</button>
        </div>
      `;
    }

    host.innerHTML = `<div class="sb-drawer">
      <div class="sb-drawer-fixed">
        ${renderCodexSubTabs("quota")}
        <div class="sb-drawer-head">
          <div style="display:grid;gap:2px;min-width:0;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <span class="sb-drawer-title">${escapeHtml(t("sbResetCreditDrawerTitle"))}</span>
              ${hasUnsavedQuotaChanges() ? `<span class="sb-pending-tag">${escapeHtml(t("orchUnsavedBadge"))}</span>` : ""}
            </div>
            ${activeAccountLabel ? `<span class="sb-drawer-sub" title="${escapeHtml(activeAccountLabel)}">${escapeHtml(t("sbQuotaActiveAccount", { label: activeAccountLabel }))}</span>` : ""}
          </div>
          <div class="sb-drawer-actions">
            <button type="button" class="btn btn-subtle" id="sb-refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("refresh"))}</span></button>
          </div>
        </div>
      </div>
      <div class="sb-drawer-scroll" data-drawer-scroll="quota">
        ${bodyHtml}
      </div>
    </div>`;
    restoreScroll("quota");
    return;
  }

  // Model & orchestration drawer
  const opts = getModelOptions();
  const renderModelSelectOptions = (selected: string, includeFollowPrimary = false): string => {
    const items: string[] = [];
    if (includeFollowPrimary) {
      items.push(`<option value="" ${!selected ? "selected" : ""}>${escapeHtml(t("sbFollowPrimary"))}</option>`);
    }
    for (const o of opts) {
      items.push(`<option value="${escapeHtml(o.id)}" ${o.id === selected ? "selected" : ""}>${escapeHtml(o.label)}</option>`);
    }
    return items.join("");
  };
  const renderEffortOptions = (efforts: string[], selected: string): string => {
    const list = selected && !efforts.includes(selected) ? [selected, ...efforts] : efforts;
    return list
      .map((e) => `<option value="${escapeHtml(e)}" ${e === selected ? "selected" : ""}>${escapeHtml(e)}</option>`)
      .join("");
  };

  const isManual = draftPrefs.mode === "manual";
  const manualEfforts = getSupportedEfforts(draftPrefs.manual_model);
  const autoEfforts = getSupportedEfforts(draftPrefs.auto_primary_model);
  const reviewEfforts = getSupportedEfforts(draftPrefs.auto_review_model || draftPrefs.auto_primary_model);

  const modeFieldsHtml = isManual
    ? `
      <div class="sb-desc">${escapeHtml(t("sbModeManualDesc"))}</div>
      <div class="sb-form-grid">
        <div class="sb-field">
          <label for="sb-manual-model">${escapeHtml(t("sbFieldManualModel"))}</label>
          <select id="sb-manual-model" class="sb-select mono">${renderModelSelectOptions(draftPrefs.manual_model || "gpt-6.2-sol")}</select>
        </div>
        <div class="sb-field">
          <label for="sb-manual-effort">${escapeHtml(t("sbFieldManualEffort"))}</label>
          <select id="sb-manual-effort" class="sb-select mono">${renderEffortOptions(manualEfforts, draftPrefs.manual_reasoning_effort || "medium")}</select>
        </div>
      </div>
    `
    : `
      <div class="sb-desc">${escapeHtml(t("sbModeAutoDesc"))}</div>
      <div class="sb-form-grid">
        <div class="sb-field">
          <label for="sb-auto-primary">${escapeHtml(t("sbFieldAutoPrimary"))}</label>
          <select id="sb-auto-primary" class="sb-select mono">${renderModelSelectOptions(draftPrefs.auto_primary_model)}</select>
        </div>
        <div class="sb-field">
          <label for="sb-auto-review">${escapeHtml(t("sbFieldAutoReview"))}</label>
          <select id="sb-auto-review" class="sb-select mono">${renderModelSelectOptions(draftPrefs.auto_review_model, true)}</select>
        </div>
      </div>
      <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbSectionStageEfforts"))}</div>
      <div class="sb-form-grid-3">
        <div class="sb-field">
          <label for="sb-stage-plan">${escapeHtml(t("sbFieldStagePlan"))}</label>
          <select id="sb-stage-plan" class="sb-select mono">${renderEffortOptions(autoEfforts, draftPrefs.auto_effort_by_stage.plan)}</select>
        </div>
        <div class="sb-field">
          <label for="sb-stage-execute">${escapeHtml(t("sbFieldStageExecute"))}</label>
          <select id="sb-stage-execute" class="sb-select mono">${renderEffortOptions(autoEfforts, draftPrefs.auto_effort_by_stage.execute)}</select>
        </div>
        <div class="sb-field">
          <label for="sb-stage-review">${escapeHtml(t("sbFieldStageReview"))}</label>
          <select id="sb-stage-review" class="sb-select mono">${renderEffortOptions(reviewEfforts, draftPrefs.auto_effort_by_stage.review)}</select>
        </div>
      </div>
      <label class="sb-check">
        <input type="checkbox" id="sb-block-high-cost" ${draftPrefs.block_high_cost_models ? "checked" : ""} />
        <span>${escapeHtml(t("sbFieldBlockHighCost"))}</span>
      </label>
      <div class="sb-field">
        <label for="sb-orch-note">${escapeHtml(t("sbFieldOrchNote"))}</label>
        <input id="sb-orch-note" class="sb-input" type="text" maxlength="200" placeholder="${escapeHtml(t("sbFieldOrchNotePh"))}" value="${escapeHtml(draftPrefs.orchestration_note)}" />
      </div>
    `;

  const biasVal = normalizeExecutionBias(draftPrefs.execution_bias);
  const savedBiasVal = normalizeExecutionBias(prefsData.execution_bias);
  const autonomyVal = normalizeAutonomyLevel(draftPrefs.default_autonomy);
  const savedAutonomyVal = normalizeAutonomyLevel(prefsData.default_autonomy);
  const profileVal = normalizeDefaultProfile(draftPrefs.default_profile);
  const savedProfileVal = normalizeDefaultProfile(prefsData.default_profile);
  const elasticVal = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
  const savedElasticVal = normalizeQuotaElasticity(prefsData.quota_elasticity);
  const exhaustedVal = normalizeExhaustedBehavior(draftPrefs.quota_exhausted_behavior);
  const wrapupOwner = normalizeWrapupOwner(draftPrefs.handback_wrapup_owner);
  const wrapupReservePct = normalizeWrapupReservePct(draftPrefs.codex_wrapup_reserve_percent);
  const savedEnabled = prefsData.codex_enabled === true;
  const savedExhaustedVal = normalizeExhaustedBehavior(prefsData.quota_exhausted_behavior);
  const savedWrapupOwner = normalizeWrapupOwner(prefsData.handback_wrapup_owner);
  const savedWrapupReservePct = normalizeWrapupReservePct(prefsData.codex_wrapup_reserve_percent);
  const savedManual = prefsData.mode === "manual";
  const liveTag = (isLive: boolean, isSelected: boolean): string =>
    isLive && !isSelected ? `<span class="sb-seg-live">${escapeHtml(t("sbEffectiveTag"))}</span>` : "";
  const activeMark = (selected: boolean): string => (selected ? `<span aria-hidden="true">✓</span>` : "");
  const isCustomSession = Boolean(prefsData.has_session_override);
  const scopeHint = isCustomSession ? t("sbSessionCustomHint") : t("sbSessionGlobalHint");

  const stratDirty =
    prefsLoaded &&
    (profileVal !== savedProfileVal ||
      biasVal !== savedBiasVal ||
      autonomyVal !== savedAutonomyVal ||
      elasticVal.enabled !== savedElasticVal.enabled ||
      elasticVal.mode !== savedElasticVal.mode);
  const biasDesc =
    biasVal === "codex_heavy"
      ? t("sbBiasCodexHeavyDesc")
      : biasVal === "agy_heavy"
        ? t("sbBiasAgyHeavyDesc")
        : t("sbBiasNativeDesc");
  const sbProfileList = [
    { id: "auto", label: t("sbProfileAuto") },
    ...(sidebarDomainProfiles.length
      ? sidebarDomainProfiles.map((p) => ({
          id: p.id,
          label: `${p.name_zh || p.name} (${p.id})${p.builtin ? "" : " ★"}`,
        }))
      : (draftPrefs.routing_policy?.builtin_profiles || [
          "software_engineering",
          "deep_debugging",
          "research_writing",
          "data_ai_automation",
          "security_audit",
          "general_auto",
        ]).map((id) => ({ id, label: id }))),
  ];
  if (!sbProfileList.some((p) => p.id === profileVal)) {
    sbProfileList.push({ id: profileVal, label: profileVal });
  }
  const sbProfileOptsHtml = sbProfileList
    .map((p) => `<option value="${escapeHtml(p.id)}" ${p.id === profileVal ? "selected" : ""}>${escapeHtml(p.label)}</option>`)
    .join("");
  const exhaustedDirty =
    prefsLoaded &&
    (exhaustedVal !== savedExhaustedVal ||
      wrapupOwner !== savedWrapupOwner ||
      (wrapupOwner === "codex" && wrapupReservePct !== savedWrapupReservePct));
  const exhaustedMismatch =
    isCustomSession &&
    prefsData.global_quota_exhausted_behavior === "ask_user" &&
    savedExhaustedVal === "auto_handback" &&
    exhaustedVal === "auto_handback";
  const exhaustedDesc =
    exhaustedVal === "ask_user"
      ? t("sbExhaustedAskUserDesc")
      : exhaustedVal === "wait_for_reset"
        ? t("sbExhaustedWaitResetDesc")
        : t("sbExhaustedAutoHandbackDesc");
  const modelBlockDirty =
    prefsLoaded &&
    (isManual !== savedManual ||
      (isManual
        ? (draftPrefs.manual_model || "gpt-6.2-sol") !== (prefsData.manual_model || "gpt-6.2-sol") ||
          (draftPrefs.manual_reasoning_effort || "medium") !== (prefsData.manual_reasoning_effort || "medium")
        : draftPrefs.auto_primary_model !== prefsData.auto_primary_model ||
          (draftPrefs.auto_review_model || "") !== (prefsData.auto_review_model || "") ||
          draftPrefs.auto_effort_by_stage.plan !== prefsData.auto_effort_by_stage.plan ||
          draftPrefs.auto_effort_by_stage.execute !== prefsData.auto_effort_by_stage.execute ||
          draftPrefs.auto_effort_by_stage.review !== prefsData.auto_effort_by_stage.review ||
          Boolean(draftPrefs.block_high_cost_models) !== Boolean(prefsData.block_high_cost_models) ||
          (draftPrefs.orchestration_note || "").trim() !== (prefsData.orchestration_note || "").trim()));
  const modelDirty = hasUnsavedModelChanges();
  const pendingTagHtml = `<span class="sb-pending-tag">${escapeHtml(t("orchPendingTag"))}</span>`;

  const strategyAndModelHtml = `
      <div class="sb-setting-block ${stratDirty ? "is-dirty" : ""}">
        <div class="sb-setting-head">
          <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbProfileTitle"))}</div>
          ${stratDirty ? pendingTagHtml : ""}
        </div>
        <div class="sb-field">
          <select id="sb-default-profile" class="sb-select mono">${sbProfileOptsHtml}</select>
        </div>
        <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);margin-top:4px;">${escapeHtml(t("sbBiasTitle"))}</div>
        <div class="sb-seg is-3col">
          <button type="button" class="sb-seg-btn ${biasVal === "capability_native" ? "is-active" : ""}" data-set-bias="capability_native">${activeMark(biasVal === "capability_native")}<span>${escapeHtml(t("sbBiasNative"))}</span>${liveTag(savedBiasVal === "capability_native", biasVal === "capability_native")}</button>
          <button type="button" class="sb-seg-btn ${biasVal === "codex_heavy" ? "is-active" : ""}" data-set-bias="codex_heavy">${activeMark(biasVal === "codex_heavy")}<span>${escapeHtml(t("sbBiasCodexHeavy"))}</span>${liveTag(savedBiasVal === "codex_heavy", biasVal === "codex_heavy")}</button>
          <button type="button" class="sb-seg-btn ${biasVal === "agy_heavy" ? "is-active" : ""}" data-set-bias="agy_heavy">${activeMark(biasVal === "agy_heavy")}<span>${escapeHtml(t("sbBiasAgyHeavy"))}</span>${liveTag(savedBiasVal === "agy_heavy", biasVal === "agy_heavy")}</button>
        </div>
        <div class="sb-desc">${escapeHtml(biasDesc)}</div>
        <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);margin-top:4px;">${escapeHtml(t("sbAutonomyTitle"))}</div>
        <div class="sb-seg is-3col">
          <button type="button" class="sb-seg-btn ${autonomyVal === "autopilot" ? "is-active" : ""}" data-set-autonomy="autopilot">${activeMark(autonomyVal === "autopilot")}<span>${escapeHtml(t("sbAutonomyAutopilot"))}</span>${liveTag(savedAutonomyVal === "autopilot", autonomyVal === "autopilot")}</button>
          <button type="button" class="sb-seg-btn ${autonomyVal === "checkpoint" ? "is-active" : ""}" data-set-autonomy="checkpoint">${activeMark(autonomyVal === "checkpoint")}<span>${escapeHtml(t("sbAutonomyCheckpoint"))}</span>${liveTag(savedAutonomyVal === "checkpoint", autonomyVal === "checkpoint")}</button>
          <button type="button" class="sb-seg-btn ${autonomyVal === "copilot" ? "is-active" : ""}" data-set-autonomy="copilot">${activeMark(autonomyVal === "copilot")}<span>${escapeHtml(t("sbAutonomyCopilot"))}</span>${liveTag(savedAutonomyVal === "copilot", autonomyVal === "copilot")}</button>
        </div>
        <label class="sb-check" style="margin-top:4px;">
          <input type="checkbox" id="sb-elastic-enabled" ${elasticVal.enabled ? "checked" : ""} />
          <span>${escapeHtml(t("sbElasticityEnable"))}</span>
        </label>
        <div class="sb-seg is-3col">
          <button type="button" class="sb-seg-btn ${elasticVal.mode === "balanced" ? "is-active" : ""}" data-set-elastic="balanced">${activeMark(elasticVal.mode === "balanced")}<span>${escapeHtml(t("sbElasticityBalanced"))}</span></button>
          <button type="button" class="sb-seg-btn ${elasticVal.mode === "conservative" ? "is-active" : ""}" data-set-elastic="conservative">${activeMark(elasticVal.mode === "conservative")}<span>${escapeHtml(t("sbElasticityConservative"))}</span></button>
          <button type="button" class="sb-seg-btn ${elasticVal.mode === "aggressive" ? "is-active" : ""}" data-set-elastic="aggressive">${activeMark(elasticVal.mode === "aggressive")}<span>${escapeHtml(t("sbElasticityAggressive"))}</span></button>
        </div>
      </div>
      <div class="sb-setting-block ${exhaustedDirty ? "is-dirty" : ""}">
        <div class="sb-setting-head">
          <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbExhaustedBehaviorTitle"))}</div>
          ${exhaustedDirty ? pendingTagHtml : ""}
        </div>
        ${
          exhaustedMismatch
            ? `<div class="agy-inline-warn" role="status">
                <span>${escapeHtml(t("sbExhaustedMismatchNotice"))}</span>
                <button type="button" class="btn btn-primary agy-mini-btn" data-codex-exhausted-fix="sb" ${Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("sbExhaustedSwitchToAskBtn"))}</button>
              </div>`
            : ""
        }
        <div class="sb-seg is-3col" role="group" aria-label="${escapeHtml(t("sbExhaustedBehaviorTitle"))}">
          <button type="button" class="sb-seg-btn ${exhaustedVal === "auto_handback" ? "is-active" : ""}" data-set-exhausted="auto_handback">${activeMark(exhaustedVal === "auto_handback")}<span>${escapeHtml(t("sbExhaustedAutoHandback"))}</span>${liveTag(savedExhaustedVal === "auto_handback", exhaustedVal === "auto_handback")}</button>
          <button type="button" class="sb-seg-btn ${exhaustedVal === "wait_for_reset" ? "is-active" : ""}" data-set-exhausted="wait_for_reset">${activeMark(exhaustedVal === "wait_for_reset")}<span>${escapeHtml(t("sbExhaustedWaitReset"))}</span>${liveTag(savedExhaustedVal === "wait_for_reset", exhaustedVal === "wait_for_reset")}</button>
          <button type="button" class="sb-seg-btn ${exhaustedVal === "ask_user" ? "is-active" : ""}" data-set-exhausted="ask_user">${activeMark(exhaustedVal === "ask_user")}<span>${escapeHtml(t("sbExhaustedAskUser"))}</span>${liveTag(savedExhaustedVal === "ask_user", exhaustedVal === "ask_user")}</button>
        </div>
        <div class="sb-desc">${escapeHtml(exhaustedDesc)}</div>
        <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);margin-top:4px;">${escapeHtml(t("sbWrapupSectionTitle"))}</div>
        <div class="sb-seg" role="group" aria-label="${escapeHtml(t("sbWrapupSectionTitle"))}">
          <button type="button" class="sb-seg-btn ${wrapupOwner === "antigravity" ? "is-active" : ""}" data-set-wrapup="antigravity">${activeMark(wrapupOwner === "antigravity")}<span>${escapeHtml(t("sbWrapupOwnerAgy"))}</span>${liveTag(savedWrapupOwner === "antigravity", wrapupOwner === "antigravity")}</button>
          <button type="button" class="sb-seg-btn ${wrapupOwner === "codex" ? "is-active" : ""}" data-set-wrapup="codex">${activeMark(wrapupOwner === "codex")}<span>${escapeHtml(t("sbWrapupOwnerCodex"))}</span>${liveTag(savedWrapupOwner === "codex", wrapupOwner === "codex")}</button>
        </div>
        ${
          wrapupOwner === "codex"
            ? `<div class="sb-field" style="margin-top:2px;">
                <label for="sb-wrapup-reserve">${escapeHtml(t("sbWrapupReserveLabel"))}</label>
                <input id="sb-wrapup-reserve" class="sb-input mono tabular" type="number" min="0" max="20" step="1" value="${escapeHtml(String(wrapupReservePct))}" style="max-width:96px;" />
              </div>`
            : ""
        }
        <div class="sb-desc">${escapeHtml(wrapupOwner === "codex" ? t("sbWrapupOwnerCodexDesc", { pct: wrapupReservePct }) : t("sbWrapupOwnerAgyDesc"))}</div>
      </div>
      <div class="sb-setting-block ${modelBlockDirty ? "is-dirty" : ""}">
        <div class="sb-setting-head">
          <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbModelControlTitle"))}</div>
          ${modelBlockDirty ? pendingTagHtml : ""}
        </div>
        <div class="sb-seg">
          <button type="button" class="sb-seg-btn ${!isManual ? "is-active" : ""}" data-set-mode="auto">${activeMark(!isManual)}<span>${escapeHtml(t("sbModeAuto"))}</span>${liveTag(!savedManual, !isManual)}</button>
          <button type="button" class="sb-seg-btn ${isManual ? "is-active" : ""}" data-set-mode="manual">${activeMark(isManual)}<span>${escapeHtml(t("sbModeManual"))}</span>${liveTag(savedManual, isManual)}</button>
        </div>
        ${modeFieldsHtml}
      </div>`;

  host.innerHTML = `<div class="sb-drawer">
    <div class="sb-drawer-fixed">
      <div class="sb-drawer-head">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="sb-drawer-title">${escapeHtml(t("sbModelDrawerTitle"))}</span>
          ${isCustomSession ? `<span class="sb-chip is-custom" style="font-size:var(--fg-fs-xs);padding:1px 7px;">${escapeHtml(t("sbSessionScopeCustom"))}</span>` : ""}
          ${modelDirty ? `<span class="sb-pending-tag">${escapeHtml(t("orchUnsavedBadge"))}</span>` : ""}
        </div>
      </div>
    </div>
    <div class="sb-drawer-scroll" data-drawer-scroll="model">
      <div class="sb-desc">${escapeHtml(scopeHint)}</div>
      ${!savedEnabled ? `<div class="sb-desc" style="color:var(--fg-warn);">${escapeHtml(t("sbCodexOffDrawerHint"))}</div>` : ""}
      ${strategyAndModelHtml}
      <div class="sb-form-foot" style="gap:6px;flex-wrap:wrap;">
        ${modelDirty ? `<div class="sb-unsaved-hint">${escapeHtml(t("sbUnsavedSaveHint"))}</div>` : ""}
        ${modelDirty ? `<button type="button" class="btn btn-subtle" id="sb-discard-model-prefs" ${Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("orchDiscardBtn"))}</button>` : ""}
        ${isCustomSession || contextClearPending ? `<button type="button" class="btn btn-subtle" id="sb-reset-session-prefs" ${Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("sbResetSessionPrefs"))}</button>` : ""}
        <button type="button" class="btn btn-primary" id="sb-save-model-prefs" ${Boolean(inFlightSessionSave) || prefsLoading || Boolean(hostBoundSessionKey && draftSessionKey !== hostBoundSessionKey) ? "disabled" : ""}>${escapeHtml(t("sbSaveSessionPolicy"))}</button>
      </div>
    </div>
  </div>`;
  restoreScroll("model");
  renderEffectiveStatusBar();
}

function mountShell(): void {
  orb?.destroy();
  orb = null;
  lastRenderSig = "";
  lastBannerSig = "";
  root.innerHTML = `
    <section class="fg-shell sb-card ${activeDrawer ? "is-drawer-open" : ""}" id="sb-card">
      <div class="sb-head">
        <div class="sb-head-left">
          <span class="sb-head-title">${escapeHtml(t("sbConsoleTitle"))}</span>
          <div id="sb-codex-toggle-host"></div>
        </div>
        <div class="sb-head-right">
          <div class="controls" aria-label="${escapeHtml(t("sbToolsGroupLabel"))}">
            <button type="button" class="btn btn-subtle btn-icon-only" id="sb-reload-panel" title="${escapeHtml(t("sbReloadPanelTitle"))}" aria-label="${escapeHtml(t("sbReloadPanelTitle"))}">${ICONS.refresh}</button>
            ${renderGithubButton()}
            ${renderLangButton()}
          </div>
        </div>
      </div>
      <div class="sb-pinned-top">
        <div class="sb-meta-groups">
          <section class="sb-accounts-group" aria-label="${escapeHtml(t("tabAccounts"))}">
            <div id="sb-agy-bar-host"></div>
            <div id="sb-account-bar-host"></div>
          </section>
          <div id="sb-status-bar-host"></div>
        </div>
      </div>
      <div id="sb-drawer-host"></div>
      <div class="sb-scroll-body" id="sb-scroll-body">
        <div id="sb-agy-alert-host"></div>
        <div id="sb-tibo-alert-host"></div>
        <div id="sb-quota-guard-host"></div>
        <div id="sb-quota-decision-host"></div>
        <div class="sb-exec-panel" id="sb-exec-panel">
          <div class="sb-exec-head">
            <div class="sb-exec-head-left">
              <span class="sb-exec-title">${escapeHtml(t("sidebarHeader"))}</span>
              <span class="phase-pill" id="sb-phase"></span>
              <span class="sb-badge mono tabular" id="sb-count" hidden></span>
            </div>
            <div class="sb-exec-head-right">
              <div class="sb-view-toggle" role="group" aria-label="Telemetry scope">
                <button type="button" class="sb-view-btn ${telemetryViewMode === "session" ? "is-active" : ""}" data-view-mode="session" aria-pressed="${telemetryViewMode === "session"}" title="${escapeHtml(t("sbViewSessionTitle"))}">${escapeHtml(t("sbViewSession"))}</button>
                <button type="button" class="sb-view-btn ${telemetryViewMode === "all" ? "is-active" : ""}" data-view-mode="all" aria-pressed="${telemetryViewMode === "all"}" title="${escapeHtml(t("sbViewAllTitle"))}">${escapeHtml(t("sbViewAll"))}</button>
              </div>
              <button type="button" class="btn btn-subtle" id="sb-copy-thread" title="${escapeHtml(t("sbCopyThreadTitle"))}" hidden>${ICONS.copy}<span>${escapeHtml(t("sbCopyThreadShort"))}</span></button>
            </div>
          </div>
          <div id="sb-view-banner-host"></div>
          <div class="sb-task-tags" id="sb-task-tags"></div>
          <div class="sb-hero">
            <div class="sb-orb"><canvas id="sb-orb-canvas" aria-hidden="true"></canvas></div>
            <div class="sb-info">
              <div class="sb-title-row">
                <span class="sb-title" id="sb-title">${escapeHtml(t("orbIdle"))}</span>
                <span class="sb-meta mono tabular" id="sb-meta"></span>
              </div>
              <div class="sb-prompt" id="sb-prompt">${escapeHtml(t("orbIdleSub"))}</div>
            </div>
          </div>
          <div id="sb-progress"></div>
          <div id="sb-steps"></div>
          <div id="sb-files"></div>
          <div id="sb-err"></div>
          <div class="sb-foot mono tabular" id="sb-foot"></div>
        </div>
      </div>
    </section>`;

  const canvas = document.getElementById("sb-orb-canvas") as HTMLCanvasElement | null;
  if (canvas) {
    try {
      orb = new ParticleOrb(canvas, 36, 26);
    } catch {
      orb = null;
    }
  }
  renderHeaderPills();
  renderTiboAlertBanner();
  quotaDecisionsCtrl.mount(document.getElementById("sb-quota-decision-host"));
  renderDrawer();
  renderState(true);
}

const RUNNING_TIP_KEYS = [
  "sbRunningTip1",
  "sbRunningTip2",
  "sbRunningTip3",
  "sbRunningTip4",
  "sbRunningTip5",
  "sbRunningTip6",
  "sbRunningTip7",
  "sbRunningTip8",
  "sbRunningTip9",
] as const;

function formatStepPreview(raw: string): string {
  const cleaned = String(raw || "")
    .replace(/^```[a-zA-Z0-9_-]*\s*/gm, "")
    .replace(/```\s*$/gm, "")
    .replace(/\s+/g, " ")
    .trim();
  return cleaned || String(raw || "").trim();
}

function renderStatusBanner(isRunning: boolean): void {
  const bannerHost = document.getElementById("sb-view-banner-host");
  if (!bannerHost) return;
  const sig = isRunning ? `run:${runningTipIndex}` : "idle";
  if (sig === lastBannerSig) return;
  lastBannerSig = sig;

  if (!isRunning) {
    bannerHost.innerHTML = "";
    return;
  }

  const idx = ((runningTipIndex % RUNNING_TIP_KEYS.length) + RUNNING_TIP_KEYS.length) % RUNNING_TIP_KEYS.length;
  const tipText = t(RUNNING_TIP_KEYS[idx]);
  bannerHost.innerHTML = `<button type="button" class="sb-view-banner is-running" data-next-tip="1" title="${escapeHtml(t("sbRunningTipTitle"))}">
    <span class="sb-view-banner-main">
      <span class="sb-chip-dot sb-dot-pulse" style="color:var(--fg-accent);"></span>
      <span class="sb-tip-tag">${escapeHtml(t("sbRunningTipPrefix"))}</span>
      <span>${escapeHtml(tipText)}</span>
    </span>
    <span class="sb-tip-idx mono tabular">${idx + 1}/${RUNNING_TIP_KEYS.length}</span>
  </button>`;
}

function renderSourceTagChip(rec: TelemetryRecord | null, isOwnedByCurrentSession: boolean): string {
  if (telemetryViewMode === "session") {
    if (!currentSessionKey) return "";
    const label = getBoundSessionDisplayLabel() || currentSessionKey.slice(0, 8);
    const tip = `${t("sbSessionBoundLabel")} · ${label}`;
    return `<span class="sb-chip sb-chip-source is-on" title="${escapeHtml(tip)}"><span class="sb-chip-dot"></span><span class="sb-chip-text">${escapeHtml(label)}</span></span>`;
  }
  if (!rec) return "";
  if (isOwnedByCurrentSession) {
    const label =
      currentSessionTitle ||
      (rec.session_key ? snapshot?.session_titles?.[rec.session_key] : null) ||
      t("sbSourceThisChatTag");
    const tip = `${t("sbSourceThisChatTag")} · ${label}`;
    return `<span class="sb-chip sb-chip-source is-on" title="${escapeHtml(tip)}"><span class="sb-chip-dot"></span><span class="sb-chip-text">${escapeHtml(label)}</span></span>`;
  }
  const otherTitle = rec.session_key ? snapshot?.session_titles?.[rec.session_key] : null;
  if (otherTitle) {
    return `<span class="sb-chip sb-chip-source is-muted" title="${escapeHtml(otherTitle)}"><span class="sb-chip-dot"></span><span class="sb-chip-text">${escapeHtml(otherTitle)}</span></span>`;
  }
  const projName = projectBasename(rec.cwd);
  if (projName) {
    return `<span class="sb-chip sb-chip-source is-muted" title="${escapeHtml(rec.cwd || projName)}"><span class="sb-chip-text">${escapeHtml(t("sbSourceProjectTag", { name: projName }))}</span></span>`;
  }
  if (!rec.session_key) {
    return `<span class="sb-chip sb-chip-source is-muted"><span class="sb-chip-text">${escapeHtml(t("sbSourceUnbound"))}</span></span>`;
  }
  return `<span class="sb-chip sb-chip-source is-muted"><span class="sb-chip-text">${escapeHtml(t("sbSourceOtherChatTag"))}</span></span>`;
}

function renderViewControls(isRunning = Boolean(liveCallId)): void {
  const buttons = root.querySelectorAll<HTMLButtonElement>("[data-view-mode]");
  buttons.forEach((btn) => {
    const active = btn.dataset.viewMode === telemetryViewMode;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
  renderStatusBanner(isRunning);
}

function isSidebarQuotaFailureRecovered(rec: TelemetryRecord | null): boolean {
  return isQuotaFailureRecovered(rec, quotaData, Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5));
}

function renderRecord(rec: TelemetryRecord | null, isRunning: boolean, force = false, recoveredQuota = false): void {
  renderStatusBanner(isRunning);
  const canMessage = Boolean(app.getHostCapabilities()?.message);
  const isOwnedByCurrentSession = Boolean(rec && currentSessionKey && rec.session_key === currentSessionKey);
  const activeOrdered = (snapshot?.active_calls || []).slice().sort((a, b) => a.call_id.localeCompare(b.call_id));
  const activeCycleIdx = rec ? activeOrdered.findIndex((c) => c.call_id === rec.call_id) : -1;
  const recSessionTitle = rec?.session_key ? snapshot?.session_titles?.[rec.session_key] || "" : "";
  const sig = rec
    ? JSON.stringify([
        telemetryViewMode,
        currentSessionKey || "",
        currentSessionTitle || "",
        recSessionTitle,
        isOwnedByCurrentSession,
        isRunning,
        rec.call_id,
        activeOrdered.length,
        activeCycleIdx,
        rec.status,
        rec.model,
        rec.reasoning_effort,
        rec.duration_ms,
        rec.progress_note,
        rec.error,
        rec.wrapup_summary || "",
        rec.wrapup_owner || "",
        rec.resets_at || "",
        rec.steps?.length || 0,
        rec.steps?.[rec.steps.length - 1]?.label || "",
        rec.changed_files?.length || 0,
      ])
    : JSON.stringify([
        "empty",
        telemetryViewMode,
        currentSessionKey || "",
        currentSessionTitle || "",
        Boolean(prefsData.codex_enabled),
        canMessage,
        recoveredQuota ? (quotaData?.primary?.remaining_percent ?? "r") : "",
      ]);
  if (!force && sig === lastRenderSig) {
    if (isRunning && rec) {
      liveStartMono = performance.now() - (rec.elapsed_ms || 0);
    }
    return;
  }
  lastRenderSig = sig;

  const cardEl = document.getElementById("sb-exec-panel") || document.getElementById("sb-card");
  const countEl = document.getElementById("sb-count");
  const phaseEl = document.getElementById("sb-phase");
  const copyBtn = document.getElementById("sb-copy-thread") as HTMLButtonElement | null;
  const tagsEl = document.getElementById("sb-task-tags");
  const titleEl = document.getElementById("sb-title");
  const metaEl = document.getElementById("sb-meta");
  const promptEl = document.getElementById("sb-prompt");
  const progEl = document.getElementById("sb-progress");
  const stepsEl = document.getElementById("sb-steps");
  const filesEl = document.getElementById("sb-files");
  const errEl = document.getElementById("sb-err");
  const footEl = document.getElementById("sb-foot");

  if (!rec) {
    displayedRecord = null;
    livePhase = "idle";
    orb?.setState("idle");
    cardEl?.classList.remove("fg-live-glow");
    cardEl?.classList.toggle("is-unbound", telemetryViewMode === "session" && !currentSessionKey);
    liveStartMono = null;
    liveCallId = null;
    currentCwd = "";
    currentThreadId = "";
    if (copyBtn) copyBtn.hidden = true;
    if (countEl) {
      countEl.hidden = true;
      countEl.textContent = "";
    }
    const isGuardPaused = Boolean(prefsData.codex_enabled && quotaData?.quota_guard?.paused);
    const isUnboundDefaultOff = !currentSessionKey && !prefsData.codex_enabled;
    if (phaseEl) {
      phaseEl.hidden = false;
      if (isUnboundDefaultOff) {
        phaseEl.textContent = t("phaseUnboundSync");
        phaseEl.style.color = "var(--fg-muted)";
        phaseEl.style.background = "var(--fg-surface-2)";
      } else if (!prefsData.codex_enabled) {
        phaseEl.textContent = t("phaseDisabled");
        phaseEl.style.color = "var(--fg-warn)";
        phaseEl.style.background = "color-mix(in srgb, var(--fg-warn) 14%, transparent)";
      } else if (isGuardPaused) {
        phaseEl.textContent = t("phasePaused");
        phaseEl.style.color = "var(--fg-err)";
        phaseEl.style.background = "color-mix(in srgb, var(--fg-err) 14%, transparent)";
      } else {
        phaseEl.textContent = t("phaseIdle");
        phaseEl.style.color = "var(--fg-ok)";
        phaseEl.style.background = "color-mix(in srgb, var(--fg-ok) 13%, transparent)";
      }
    }
    if (titleEl) {
      titleEl.textContent = isUnboundDefaultOff
        ? t("sbCodexReadyTitle")
        : !prefsData.codex_enabled
          ? t("orbDisabledTitle")
          : isGuardPaused
            ? t("orbGuardPausedTitle")
            : t("sbCodexReadyTitle");
    }
    if (metaEl) metaEl.textContent = "";
    if (promptEl) {
      promptEl.title = "";
      if (isUnboundDefaultOff) {
        promptEl.textContent = t("sbSessionUnboundDefaultDesc");
      } else if (!prefsData.codex_enabled) {
        promptEl.textContent = t("sbCodexDisabledDesc");
      } else if (isGuardPaused) {
        promptEl.textContent = t("orbGuardPausedSub");
      } else if (recoveredQuota && typeof quotaData?.primary?.remaining_percent === "number") {
        promptEl.textContent = t("sbQuotaRecoveredIdle", { pct: quotaData.primary.remaining_percent });
      } else if (telemetryViewMode === "all") {
        promptEl.textContent = t("sbAllIdleNoCall");
      } else if (currentSessionKey) {
        promptEl.textContent = t("sbSessionIdleNoCall");
      } else {
        promptEl.textContent = t("sbSessionReadyUnboundHint");
      }
    }
    setElementHtmlIfChanged(tagsEl, renderSourceTagChip(null, false));
    setElementHtmlIfChanged(progEl, "");
    setElementHtmlIfChanged(stepsEl, "");
    setElementHtmlIfChanged(filesEl, "");
    setElementHtmlIfChanged(errEl, "");
    setElementHtmlIfChanged(
      footEl,
      telemetryViewMode === "session" && !currentSessionKey && canMessage
        ? `<span></span><button type="button" class="btn btn-subtle" id="sb-sync-session" title="${escapeHtml(t("sbSyncSessionTitle"))}">${ICONS.refresh}<span>${escapeHtml(t("sbSyncSessionBtn"))}</span></button>`
        : "",
    );
    return;
  }

  displayedRecord = rec;
  currentCwd = rec.cwd || "";
  currentThreadId = rec.thread_id || "";
  if (copyBtn) copyBtn.hidden = !currentThreadId;

  const steps = rec.steps || [];
  const phase = resolveOrbPhase(isRunning, rec.status, steps);
  const tone = phaseColor(phase);
  livePhase = phase;
  orb?.setState(phase);
  cardEl?.classList.toggle("fg-live-glow", isRunning);
  cardEl?.classList.remove("is-unbound");

  if (countEl) {
    const stepCount = typeof rec.step_count === "number" && rec.step_count > 0 ? rec.step_count : (steps.length || 1);
    countEl.hidden = !isRunning;
    countEl.textContent = isRunning ? t("sbStepsCount", { n: stepCount }) : "";
  }
  if (phaseEl) {
    phaseEl.hidden = false;
    phaseEl.textContent = phaseBadgeLabel(phase);
    phaseEl.style.color = tone;
    phaseEl.style.background = `color-mix(in srgb, ${tone} 13%, transparent)`;
  }

  if (tagsEl) {
    const tagParts: string[] = [];
    const sourceChip = renderSourceTagChip(rec, isOwnedByCurrentSession);
    if (sourceChip) tagParts.push(sourceChip);
    if (rec.model) {
      tagParts.push(`<span class="sb-chip is-custom mono">${escapeHtml(rec.model)}</span>`);
    }
    if (rec.reasoning_effort) {
      const effortKey = rec.reasoning_effort.trim().toLowerCase();
      const effortCls = effortToneClass(effortKey);
      const effortIdx = (DEFAULT_REASONING_EFFORTS as readonly string[]).indexOf(effortKey) + 1;
      const barLevel = effortIdx > 0
        ? Math.min(4, effortIdx)
        : (effortKey === "max" || effortKey === "ultra" || effortKey === "persistent" ? 4 : 0);
      const bars = barLevel
        ? `<span class="effort-bars" aria-hidden="true">${[1, 2, 3, 4]
            .map((i) => `<i class="${i <= barLevel ? "on" : ""}" style="height:${4 + i * 2}px"></i>`)
            .join("")}</span>`
        : "";
      tagParts.push(
        `<span class="sb-chip sb-chip-effort${effortCls ? ` ${effortCls}` : ""}">${escapeHtml(t("sbTaskEffortPrefix"))} <span class="mono">${escapeHtml(rec.reasoning_effort)}</span>${bars}</span>`,
      );
    }
    setElementHtmlIfChanged(tagsEl, tagParts.join(""));
  }

  if (isRunning) {
    liveCallId = rec.call_id;
    liveStartMono = performance.now() - (rec.elapsed_ms || 0);
    const elapsed = formatDuration(rec.elapsed_ms || 0);
    const ticks = 12;
    const rawPct = Math.min(92, 16 + steps.length * 14);
    const done = Math.max(1, Math.min(ticks - 1, Math.round((rawPct / 100) * ticks)));
    const pct = Math.round((done / ticks) * 100);
    if (titleEl) titleEl.textContent = phaseTitle(phase, elapsed);
    if (metaEl) metaEl.textContent = "";
    setElementHtmlIfChanged(
      progEl,
      `<div class="dot-progress">
        <div class="dot-pill shimmer-bar" style="width:${Math.max(16, Math.round(pct * 0.45))}%;background:${tone};opacity:0.94;"></div>
        <div class="dot-ticks">${Array.from(
          { length: ticks },
          (_, i) => `<span class="dot-tick" style="${i < done ? `background:${tone};opacity:0.78;` : ""}"></span>`,
        ).join("")}</div>
        <span class="dot-progress-num mono tabular">${done}/${ticks} · ${pct}%</span>
      </div>`,
    );
  } else {
    liveStartMono = null;
    liveCallId = null;
    const ticks = 12;
    const isDone = phase === "completed";
    const isHandback = phase === "handed_back";
    const isWaitingReset = phase === "waiting_reset";
    const done = isDone ? ticks : Math.max(1, Math.min(ticks - 1, steps.length));
    const pct = isDone ? 100 : Math.round((done / ticks) * 100);
    const pillToneCls = isDone
      ? "is-done"
      : isHandback
        ? "is-handback"
        : isWaitingReset
          ? "is-waiting"
          : "is-failed";
    const tickTone = isHandback
      ? "var(--fg-info)"
      : isWaitingReset
        ? "var(--fg-warn)"
        : "var(--fg-err)";
    if (titleEl) titleEl.textContent = phaseTitle(phase, "");
    if (metaEl) metaEl.textContent = formatDuration(rec.duration_ms);
    setElementHtmlIfChanged(
      progEl,
      `<div class="dot-progress">
        <div class="dot-pill ${pillToneCls}" style="width:${isDone ? 100 : Math.max(18, pct)}%"></div>
        ${
          isDone
            ? ""
            : `<div class="dot-ticks">${Array.from(
                { length: ticks },
                (_, i) => `<span class="dot-tick" style="${i < done ? `background:${tickTone};opacity:0.65;` : ""}"></span>`,
              ).join("")}</div>`
        }
        <span class="dot-progress-num mono tabular">${done}/${ticks} · ${pct}%</span>
      </div>`,
    );
  }

  if (promptEl) {
    promptEl.textContent = rec.prompt_preview || rec.progress_note || shortCwd(rec.cwd);
    promptEl.title = rec.prompt_preview || rec.cwd || "";
  }

  if (stepsEl) {
    const shown = steps.slice(-6);
    setElementHtmlIfChanged(
      stepsEl,
      shown.length
        ? `<div class="step-list">${shown
            .map((step, i) => {
              const active = isRunning && i === shown.length - 1;
              const iconHtml = active ? stepKindIcon(step.kind) : ICONS.check;
              const iconColor = active ? tone : "var(--fg-ok)";
              const preview = formatStepPreview(step.label);
              return `<div class="step-item ${active ? "is-active" : ""}">
              <span class="step-icon ${active ? "is-pulse" : ""}" style="color:${iconColor};">${iconHtml}</span>
              <span class="step-label" title="${escapeHtml(step.label)}">${escapeHtml(preview)}</span>
              <span class="mono subtle step-time">${escapeHtml(formatClockTime(step.ts))}</span>
            </div>`;
            })
            .join("")}</div>`
        : "",
    );
  }

  setElementHtmlIfChanged(
    filesEl,
    !isRunning && rec.changed_files?.length
      ? `<div class="sb-files"><span class="sb-files-title">${escapeHtml(t("sidebarFilesLabel"))}</span>${renderFileChips(rec.changed_files)}</div>`
      : "",
  );

  let statusNoteHtml = "";
  if (rec.status === "handed_back") {
    const headLabel = rec.wrapup_owner === "codex" ? t("sbWrapupCardTitleCodex") : t("sbWrapupCardTitleAgy");
    const bodySummary = rec.wrapup_summary || rec.summary_preview || "";
    statusNoteHtml = `<div class="sb-state-note is-handback">
      <div class="sb-state-note-head"><span>${escapeHtml(headLabel)}</span></div>
      ${bodySummary ? `<div>${escapeHtml(bodySummary)}</div>` : ""}
    </div>`;
  } else if (rec.status === "waiting_reset") {
    const resetTime =
      formatResetTime(rec.resets_at ?? quotaData?.quota_guard?.resets_at, true) ||
      rec.resets_at_iso ||
      quotaData?.quota_guard?.resets_at_iso ||
      "";
    const waitDesc = resetTime ? t("sbWaitingResetCardDesc", { time: resetTime }) : t("sbWaitingResetCardUnknown");
    statusNoteHtml = `<div class="sb-state-note is-waiting">
      <div class="sb-state-note-head"><span>${escapeHtml(t("sbWaitingResetCardTitle"))}</span></div>
      <div>${escapeHtml(waitDesc)}</div>
    </div>`;
  } else if (rec.error) {
    statusNoteHtml = `<div class="sb-err">${escapeHtml(rec.error)}</div>`;
  }
  setElementHtmlIfChanged(errEl, statusNoteHtml);

  if (footEl) {
    const left = [rec.sandbox, rec.token_usage ? `${formatTokens(rec.token_usage.total_tokens)} tok` : ""]
      .filter(Boolean)
      .join(" · ");
    const cycleBtn =
      telemetryViewMode === "all" && isRunning && activeOrdered.length > 1 && activeCycleIdx >= 0
        ? `<button type="button" class="btn btn-subtle" data-cycle-live="1" title="${escapeHtml(t("sbSwitchLiveTaskTitle"))}" style="height:23px;padding:0 8px;font-size:var(--fg-fs-xs);">${escapeHtml(t("sbSwitchLiveTask", { i: activeCycleIdx + 1, n: activeOrdered.length }))}</button>`
        : "";
    const right =
      telemetryViewMode === "session" && isRunning && rec.job_id && isOwnedByCurrentSession
        ? `<button type="button" class="btn btn-danger" data-cancel="${escapeHtml(rec.job_id)}">${escapeHtml(t("cancel"))}</button>`
        : !isRunning
          ? `<div style="display:inline-flex;align-items:center;gap:6px;margin-left:auto;">
              <span class="sb-foot-cwd">${escapeHtml(shortCwd(rec.cwd))}</span>
              <button type="button" class="btn btn-subtle" data-dismiss-record="${escapeHtml(rec.call_id)}" title="${escapeHtml(t("sbDismissRecordTitle"))}" style="height:23px;padding:0 8px;font-size:var(--fg-fs-xs);">${escapeHtml(t("sbDismissRecordBtn"))}</button>
            </div>`
          : `<div style="display:inline-flex;align-items:center;gap:6px;margin-left:auto;">
              ${cycleBtn}
              <span class="sb-foot-cwd">${escapeHtml(shortCwd(rec.cwd))}</span>
            </div>`;
    setElementHtmlIfChanged(footEl, `<span>${escapeHtml(left || formatPublicToolName(rec.tool))}</span>${right}`);
  }
}

function renderState(force = false): void {
  renderViewControls();
  if (telemetryViewMode === "session") {
    if (!currentSessionKey) {
      // Strictly never render calls from other conversations or unbound session_key=null records.
      renderRecord(null, false, force);
      return;
    }
    if (!snapshot) {
      renderRecord(null, false, force);
      return;
    }
    if (
      snapshot.quota &&
      (!quotaData || (snapshot.quota.fetched_at ?? 0) > (quotaData.fetched_at ?? 0)) &&
      (!accountPoolData?.active_account_id ||
        !snapshot.quota.account_id ||
        snapshot.quota.account_id === accountPoolData.active_account_id)
    ) {
      quotaData = snapshot.quota;
      renderHeaderPills();
      if ((activeDrawer === "quota" || activeDrawer === "accounts") && !isEditingDrawer()) {
        renderDrawer();
      }
    }
    const activeCalls = snapshot.active_calls || [];
    const historyCalls = snapshot.history || [];

    const scopedActive = activeCalls.find((r) => r.session_key === currentSessionKey);
    if (scopedActive) {
      renderRecord(scopedActive, true, force);
      return;
    }
    const scopedLatest = historyCalls.find((r) => r.session_key === currentSessionKey) || null;
    if (scopedLatest && (scopedLatest.call_id === dismissedRecordId || isSidebarQuotaFailureRecovered(scopedLatest))) {
      renderRecord(null, false, force, isSidebarQuotaFailureRecovered(scopedLatest));
      return;
    }
    renderRecord(scopedLatest, false, force);
    return;
  }

  if (!snapshot) {
    renderRecord(null, false, force);
    return;
  }
  if (
    snapshot.quota &&
    (!quotaData || (snapshot.quota.fetched_at ?? 0) > (quotaData.fetched_at ?? 0)) &&
    (!accountPoolData?.active_account_id ||
      !snapshot.quota.account_id ||
      snapshot.quota.account_id === accountPoolData.active_account_id)
  ) {
    quotaData = snapshot.quota;
    renderHeaderPills();
    if ((activeDrawer === "quota" || activeDrawer === "accounts") && !isEditingDrawer()) {
      renderDrawer();
    }
  }
  const activeCalls = snapshot.active_calls || [];
  const historyCalls = snapshot.history || [];
  if (activeCalls.length) {
    let selected = stickyLiveCallId ? activeCalls.find((c) => c.call_id === stickyLiveCallId) || null : null;
    if (!selected) {
      selected = activeCalls[0];
      stickyLiveCallId = selected.call_id;
    }
    renderRecord(selected, true, force);
    return;
  }
  stickyLiveCallId = null;
  const latest = historyCalls[0] || null;
  if (latest && latest.call_id === dismissedRecordId) {
    renderRecord(null, false, force);
    return;
  }
  if (latest && isSidebarQuotaFailureRecovered(latest)) {
    const fallbackRecent = historyCalls.find(
      (r) => r.call_id !== dismissedRecordId && !isSidebarQuotaFailureRecovered(r),
    );
    if (fallbackRecent) {
      renderRecord(fallbackRecent, false, force);
      return;
    }
    renderRecord(null, false, force, true);
    return;
  }
  renderRecord(latest, false, force);
}

function scheduleSidebarTelemetryPoll(fastRetry = false): void {
  if (telemetryPollTimer !== null) {
    window.clearTimeout(telemetryPollTimer);
    telemetryPollTimer = null;
  }
  if (document.hidden || lifecycleAbort.signal.aborted) return;
  const delayMs = liveCallId || fastRetry ? 1000 : 2500;
  telemetryPollTimer = window.setTimeout(() => {
    telemetryPollTimer = null;
    if (!document.hidden && !lifecycleAbort.signal.aborted) {
      void fetchTelemetry();
    }
  }, delayMs);
}

function reconcileSidebarActivation(rawActivation: unknown): boolean {
  if (inFlightSessionSave) {
    return false;
  }
  const decision = decideSidebarActivationSync({
    activation: normalizeSidebarActivation(rawActivation),
    lastSeenSeq: lastSeenActivationSeq,
    initialized: activationSyncInitialized,
    hostContextSessionKey,
    hostBoundSessionKey,
    pageBootMs,
  });
  activationSyncInitialized = true;
  lastSeenActivationSeq = decision.nextSeenSeq;
  if (decision.kind !== "apply") {
    return false;
  }
  const prevBoundKey = hostBoundSessionKey;
  const switchedSession = prevBoundKey !== decision.sessionKey;
  if (decision.switchToSessionView) {
    telemetryViewMode = "session";
    hasAppliedDefaultView = true;
  }
  const changed = commitSessionKey(decision.sessionKey, "explicit", { isHostConfirmed: true });
  // Always bump bindingGeneration and prefsReqSeq so any in-flight save or stale prefs for another session
  // (or an older prefs read for the same session) cannot overwrite this newly arrived activation state.
  bumpBindingGeneration(telemetryViewMode === "session" && (changed || decision.switchToSessionView));
  prefsReqSeq += 1;
  suppressTempReplayForKey = decision.sessionKey;
  if (switchedSession) {
    draftSessionKey = null;
  }
  if (pendingConfigSync?.sessionKey === decision.sessionKey || decision.codexEnabled) {
    pendingConfigSync = null;
  }
  void fetchPrefs(switchedSession, { force: true });
  refreshQuotaDecisionsScoped(true);
  renderState(true);
  void fetchTelemetry(true);
  return true;
}

function reconcileSidebarInvocation(rawInvocation: unknown): boolean {
  const normalized = normalizeSidebarInvocation(rawInvocation);
  if (inFlightSessionSave) {
    if (normalized && normalized.seq > lastSeenInvocationSeq) {
      pendingInvocationWhileSaving = normalized;
    }
    return false;
  }
  const effectiveBoundKey = hostBoundSessionKey ?? currentSessionKey ?? null;
  const decision = decideSidebarInvocationSync({
    invocation: normalized,
    lastSeenSeq: lastSeenInvocationSeq,
    initialized: invocationSyncInitialized,
    hostContextSessionKey,
    hostBoundSessionKey: effectiveBoundKey,
    pageBootMs,
  });
  invocationSyncInitialized = true;
  lastSeenInvocationSeq = decision.nextSeenSeq;
  if (decision.kind === "ignore") {
    return false;
  }
  if (decision.kind === "refresh") {
    if (!hostBoundSessionKey && currentSessionKey === decision.sessionKey) {
      commitSessionKey(decision.sessionKey, "explicit", { isHostConfirmed: true });
    }
    void fetchPrefs(false, { force: true });
    refreshQuotaDecisionsScoped(true);
    return false;
  }
  const prevBoundKey = hostBoundSessionKey;
  const switchedSession = prevBoundKey !== decision.sessionKey;
  const changed = commitSessionKey(decision.sessionKey, "explicit", { isHostConfirmed: true });
  bumpBindingGeneration(telemetryViewMode === "session" && (changed || switchedSession));
  prefsReqSeq += 1;
  suppressTempReplayForKey = decision.sessionKey;
  if (switchedSession) {
    draftSessionKey = null;
    if (pendingConfigSync && pendingConfigSync.sessionKey !== decision.sessionKey) {
      pendingConfigSync = null;
    }
  }
  void fetchPrefs(switchedSession, { force: true });
  refreshQuotaDecisionsScoped(true);
  renderState(true);
  void fetchTelemetry(true);
  return true;
}

function flushPendingInvocationAfterSave(): void {
  if (inFlightSessionSave || !pendingInvocationWhileSaving) return;
  const queued = pendingInvocationWhileSaving;
  pendingInvocationWhileSaving = null;
  reconcileSidebarInvocation(queued);
}

function reconcileSidebarStatusSync(rawSync: unknown): boolean {
  if (inFlightSessionSave) {
    return false;
  }
  const effectiveBoundKey = hostBoundSessionKey ?? currentSessionKey ?? null;
  const decision = decideSidebarStatusSync({
    sync: normalizeSidebarSync(rawSync),
    lastSeenSeq: lastSeenSyncSeq,
    initialized: statusSyncInitialized,
    hostContextSessionKey,
    hostBoundSessionKey: effectiveBoundKey,
  });
  statusSyncInitialized = true;
  lastSeenSyncSeq = decision.nextSeenSeq;
  if (decision.kind === "ignore") {
    return false;
  }
  if (decision.kind === "refresh") {
    if (!hostBoundSessionKey && currentSessionKey === decision.sessionKey) {
      commitSessionKey(decision.sessionKey, "explicit", { isHostConfirmed: true });
    }
    const clearedPending = pendingConfigSync?.sessionKey === decision.sessionKey;
    if (clearedPending) {
      pendingConfigSync = null;
    }
    if (prefsLoaded && clearedPending) {
      void syncConversationContext(prefsData);
    }
    void fetchPrefs(false, { force: true });
    refreshQuotaDecisionsScoped(true);
    return false;
  }
  const prevBoundKey = hostBoundSessionKey;
  const switchedSession = prevBoundKey !== decision.sessionKey;
  const changed = commitSessionKey(decision.sessionKey, "explicit", { isHostConfirmed: true });
  bumpBindingGeneration(telemetryViewMode === "session" && changed);
  prefsReqSeq += 1;
  suppressTempReplayForKey = decision.sessionKey;
  if (switchedSession) {
    draftSessionKey = null;
  }
  if (pendingConfigSync?.sessionKey === decision.sessionKey) {
    pendingConfigSync = null;
  }
  void fetchPrefs(switchedSession, { force: true });
  refreshQuotaDecisionsScoped(true);
  renderState(true);
  void fetchTelemetry(true);
  return true;
}

async function fetchTelemetry(force = true): Promise<void> {
  const mode = telemetryViewMode;
  const boundKey = currentSessionKey;
  const activationProbeOnly = mode === "session" && !boundKey;
  const gen = bindingGeneration;
  const reqKey = `${gen}:${mode}:${boundKey || (activationProbeOnly ? "__probe__" : "")}`;
  if (!force && telemetryInFlightKey === reqKey) {
    return;
  }
  const seq = ++telemetryReqSeq;
  telemetryInFlightKey = reqKey;
  let loadedOk = false;
  try {
    const args: Record<string, unknown> =
      mode === "all"
        ? { limit: 10, session_only: false }
        : activationProbeOnly
          ? { limit: 1, session_only: true }
          : {
              limit: 10,
              session_key: boundKey,
              session_only: true,
            };
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_GET_TELEMETRY,
      arguments: args,
    });
    if (seq !== telemetryReqSeq || gen !== bindingGeneration || telemetryViewMode !== mode) return;
    if (mode === "session" && boundKey && currentSessionKey !== boundKey) return;
    if (!res?.isError) {
      const rawData = extractStructuredPayload<TelemetrySnapshot>(res);
      if (rawData) {
        const data = normalizeTelemetrySnapshot(rawData);
        if (reconcileSidebarActivation(data.last_activation)) {
          const inv = normalizeSidebarInvocation(data.last_invocation);
          if (
            inv &&
            inv.seq > lastSeenInvocationSeq &&
            (inv.session_key === hostBoundSessionKey || (!invocationSyncInitialized && inv.started_at_ms < pageBootMs))
          ) {
            lastSeenInvocationSeq = inv.seq;
          }
          invocationSyncInitialized = true;
          if (!statusSyncInitialized) {
            reconcileSidebarStatusSync(data.last_sync);
          }
          loadedOk = true;
          return;
        }
        if (reconcileSidebarInvocation(data.last_invocation)) {
          if (!statusSyncInitialized) {
            reconcileSidebarStatusSync(data.last_sync);
          }
          loadedOk = true;
          return;
        }
        if (reconcileSidebarStatusSync(data.last_sync)) {
          loadedOk = true;
          return;
        }
        if (activationProbeOnly) {
          loadedOk = true;
          renderState();
          return;
        }
        const prevActiveCount = snapshot?.active_calls?.length ?? 0;
        syncSessionMetadataFromSnapshot(data);
        snapshot = data;
        loadedOk = true;
        renderState();
        const nextActiveCount = data.active_calls?.length ?? 0;
        if (prevActiveCount > 0 && nextActiveCount < prevActiveCount) {
          void fetchQuota(true);
        }
      }
    }
  } catch {
    // Ignore transient polling failures.
  } finally {
    if (seq === telemetryReqSeq) {
      telemetryInFlightKey = null;
      scheduleSidebarTelemetryPoll(!loadedOk && !snapshot);
    }
  }
}

async function fetchSidebarProfiles(): Promise<void> {
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_PROFILES,
      arguments: { action: "list" },
    });
    const data = extractStructuredPayload<{ profiles?: DomainProfilePayload[] }>(res);
    if (Array.isArray(data?.profiles) && !res?.isError) {
      sidebarDomainProfiles = data.profiles;
      if (activeDrawer === "model") renderDrawer();
    }
  } catch {
    // Fall back gracefully to routing_policy.builtin_profiles.
  }
}

function syncDraftFromDom(): void {
  if (activeDrawer === "quota") {
    const chk = document.getElementById("sb-auto-credit-chk") as HTMLInputElement | null;
    if (chk) draftPrefs.reset_credit_policy.allow_model_auto_use = chk.checked;
    const vr = (document.getElementById("sb-cond-reserve") as HTMLInputElement | null)?.value;
    if (vr !== undefined && vr !== "" && Number.isFinite(Number(vr))) {
      draftPrefs.reset_credit_policy.min_reset_credits_reserve = Number(vr);
    }
    const tiboChk = document.getElementById("sb-tibo-enable-chk") as HTMLInputElement | null;
    if (tiboChk) draftPrefs.tibo_monitor_enabled = tiboChk.checked;
    const cardSel = document.getElementById("sb-credit-select") as HTMLSelectElement | null;
    if (cardSel) {
      const selAcc = (cardSel.dataset.creditAccount || "").trim();
      const curAcc = (accountPoolData?.active_account_id || quotaData?.account_id || "").trim();
      if (!selAcc || !curAcc || selAcc === curAcc) {
        selectedCreditId = cardSel.value;
      } else {
        selectedCreditId = "";
      }
    }
    syncResetScenariosFromDom(draftPrefs.reset_credit_policy.scenarios, "sb");
  } else if (activeDrawer === "model") {
    const profSel = document.getElementById("sb-default-profile") as HTMLSelectElement | null;
    if (profSel) draftPrefs.default_profile = normalizeDefaultProfile(profSel.value);
    const elChk = document.getElementById("sb-elastic-enabled") as HTMLInputElement | null;
    if (elChk) draftPrefs.quota_elasticity = { ...normalizeQuotaElasticity(draftPrefs.quota_elasticity), enabled: elChk.checked };
    const wr = (document.getElementById("sb-wrapup-reserve") as HTMLInputElement | null)?.value;
    if (wr !== undefined && wr !== "" && Number.isFinite(Number(wr))) {
      draftPrefs.codex_wrapup_reserve_percent = normalizeWrapupReservePct(wr);
    }
    if (draftPrefs.mode === "manual") {
      const m = (document.getElementById("sb-manual-model") as HTMLSelectElement | null)?.value;
      const e = (document.getElementById("sb-manual-effort") as HTMLSelectElement | null)?.value;
      if (m) draftPrefs.manual_model = m;
      if (e) draftPrefs.manual_reasoning_effort = e;
    } else {
      const p = (document.getElementById("sb-auto-primary") as HTMLSelectElement | null)?.value;
      const r = (document.getElementById("sb-auto-review") as HTMLSelectElement | null)?.value;
      const pl = (document.getElementById("sb-stage-plan") as HTMLSelectElement | null)?.value;
      const ex = (document.getElementById("sb-stage-execute") as HTMLSelectElement | null)?.value;
      const rv = (document.getElementById("sb-stage-review") as HTMLSelectElement | null)?.value;
      const bh = (document.getElementById("sb-block-high-cost") as HTMLInputElement | null)?.checked;
      const nt = (document.getElementById("sb-orch-note") as HTMLInputElement | null)?.value;
      if (p) draftPrefs.auto_primary_model = p;
      if (r !== undefined) draftPrefs.auto_review_model = r;
      if (pl) draftPrefs.auto_effort_by_stage.plan = pl;
      if (ex) draftPrefs.auto_effort_by_stage.execute = ex;
      if (rv) draftPrefs.auto_effort_by_stage.review = rv;
      if (bh !== undefined) draftPrefs.block_high_cost_models = bh;
      if (nt !== undefined) draftPrefs.orchestration_note = nt;
    }
  }
}

function isEditingDrawer(): boolean {
  const host = document.getElementById("sb-drawer-host");
  const active = document.activeElement;
  if (!host || !active || !host.contains(active)) return false;
  const tag = active.tagName.toUpperCase();
  return tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA";
}

function currentActiveCodexAccountId(): string {
  if (committedCodexAccountId) return committedCodexAccountId;
  const poolAcc = typeof accountPoolData?.active_account_id === "string" ? accountPoolData.active_account_id.trim() : "";
  if (poolAcc) return poolAcc;
  const quotaAcc = typeof quotaData?.account_id === "string" ? quotaData.account_id.trim() : "";
  return quotaAcc;
}

function invalidateModelListCache(): void {
  modelsReqSeq += 1;
  modelsInFlightByKey.clear();
  modelList = [];
  modelListSessionKey = null;
  modelListAccountId = null;
}

function onSidebarSessionIdentityChanged(): void {
  const normalizedSession = currentSessionKey || "";
  if (modelListSessionKey !== normalizedSession || modelsInFlightByKey.size > 0) {
    invalidateModelListCache();
    if (activeDrawer === "model" && prefsData.codex_enabled) {
      void fetchModels(true);
    }
  }
}

function applyCommittedCodexAccountChange(
  nextActiveId: string | null | undefined,
  nextPool?: AccountPoolPayload | null,
): boolean {
  const candidateNext = nextPool?.active_account_id ?? nextActiveId;
  const effectiveNext = typeof candidateNext === "string" && candidateNext.trim() ? candidateNext.trim() : null;
  const prevCommitted = committedCodexAccountId || null;
  const prevPoolAcc =
    typeof accountPoolData?.active_account_id === "string" && accountPoolData.active_account_id.trim()
      ? accountPoolData.active_account_id.trim()
      : null;
  const prevQuotaAcc =
    typeof quotaData?.account_id === "string" && quotaData.account_id.trim()
      ? quotaData.account_id.trim()
      : null;
  const prevModelAcc = modelListAccountId && modelListAccountId.trim() ? modelListAccountId.trim() : null;
  const changedFromCommitted = Boolean(effectiveNext && prevCommitted && effectiveNext !== prevCommitted);
  const changedFromPool = Boolean(effectiveNext && prevPoolAcc && effectiveNext !== prevPoolAcc);
  const changedFromQuota = Boolean(effectiveNext && prevQuotaAcc && effectiveNext !== prevQuotaAcc);
  const changedFromModel = Boolean(effectiveNext && prevModelAcc && effectiveNext !== prevModelAcc);
  const changedFromRedeem = Boolean(effectiveNext && confirmRedeemAccountId && effectiveNext !== confirmRedeemAccountId);

  // Commit the new account identity and pool snapshot BEFORE triggering dependent refreshes.
  if (nextPool) {
    accountPoolData = nextPool;
  }
  if (effectiveNext) {
    committedCodexAccountId = effectiveNext;
  }

  if (!changedFromCommitted && !changedFromPool && !changedFromQuota && !changedFromModel && !changedFromRedeem) {
    return false;
  }
  confirmResetOpen = false;
  confirmRedeemAccountId = null;
  selectedCreditId = "";
  lastRedeemError = null;
  pendingRedeemKey = loadPendingRedeemKey(effectiveNext);
  if (changedFromCommitted || changedFromQuota || changedFromPool) {
    quotaReqSeq += 1;
    quotaInFlightByKey.clear();
    quotaData = null;
  }
  if (changedFromCommitted || changedFromQuota || changedFromPool || changedFromModel) {
    invalidateModelListCache();
    if (activeDrawer === "model" && prefsData.codex_enabled) {
      void fetchModels(true);
    }
  }
  return true;
}

async function fetchQuota(force = false): Promise<void> {
  const inflightKey = `${currentSessionKey || ""}:${currentActiveCodexAccountId()}:${force ? "1" : "0"}`;
  const existing = quotaInFlightByKey.get(inflightKey);
  if (existing) {
    return existing;
  }
  const reqSeq = ++quotaReqSeq;
  const run = (async () => {
  try {
    const args: Record<string, unknown> = { force };
    if (currentSessionKey) args.session_key = currentSessionKey;
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_QUOTA, arguments: args });
    if (reqSeq !== quotaReqSeq) return;
    const data = extractStructuredPayload<QuotaPayload>(res);
    if (data) {
      if (data.rotated_to_account_id && data.rotated_to_account_id !== data.account_id) {
        applyCommittedCodexAccountChange(data.rotated_to_account_id);
        quotaData = null;
        renderHeaderPills();
        if (activeDrawer === "quota" || activeDrawer === "accounts") renderDrawer();
        void fetchAccountPool().then((refreshed) => {
          if (!refreshed) void fetchQuota(true);
        });
        return;
      }
      if (
        accountPoolData?.active_account_id &&
        data.account_id &&
        data.account_id !== accountPoolData.active_account_id
      ) {
        applyCommittedCodexAccountChange(data.account_id);
        renderHeaderPills();
        if (activeDrawer === "quota" || activeDrawer === "accounts") renderDrawer();
        if (!quotaPoolResyncInFlight) {
          quotaPoolResyncInFlight = true;
          void fetchAccountPool()
            .then((refreshed) => {
              if (!refreshed) return fetchQuota(true);
            })
            .finally(() => {
              quotaPoolResyncInFlight = false;
            });
        }
        return;
      }
      if (typeof data.account_id === "string" && data.account_id.trim()) {
        committedCodexAccountId = data.account_id.trim();
      }
      quotaPoolResyncInFlight = false;
      quotaData = data;
      syncCodexQuotaUnavailableBoundary();
      const g = data.quota_guard;
      const nextGuardKey = `${Boolean(g?.paused)}|${g?.strategy_tier || ""}|${g?.resets_at ?? ""}|${Boolean(g?.can_rotate)}|${g?.next_available_account || ""}|${g?.disposition?.action_required || ""}|${g?.disposition?.agy_availability || ""}|${g?.disposition?.rotation_state || ""}`;
      if (nextGuardKey !== lastQuotaGuardKey) {
        lastQuotaGuardKey = nextGuardKey;
        if (hostBoundSessionKey) {
          void syncConversationContext(prefsData);
        }
        refreshQuotaDecisionsScoped(true);
      }
      renderHeaderPills();
      renderState(true);
      const activePoolEntry = accountPoolData?.accounts?.find((a) => a.is_active);
      if (
        data.available &&
        typeof data.fetched_at === "number" &&
        activePoolEntry &&
        (!activePoolEntry.last_checked_at || data.fetched_at > activePoolEntry.last_checked_at)
      ) {
        void fetchAccountPool();
      }
      if (prefsData.tibo_monitor_enabled !== false) {
        void fetchTiboStatus(false);
      }
      if ((activeDrawer === "quota" || activeDrawer === "accounts") && (force || !isEditingDrawer())) {
        syncDraftFromDom();
        renderDrawer();
      }
    }
  } catch {
    // Ignore transient quota read failures.
  }
  })();
  const tracked = run.finally(() => {
    if (quotaInFlightByKey.get(inflightKey) === tracked) {
      quotaInFlightByKey.delete(inflightKey);
    }
  });
  quotaInFlightByKey.set(inflightKey, tracked);
  return tracked;
}

function syncLoginPollingFromPool(pool: AccountPoolPayload | null): void {
  const pl = pool?.pending_login;
  if (pl?.active) {
    if (loginPollTimer === null) {
      loginPollTimer = window.setInterval(() => {
        if (!document.hidden) void fetchAccountPool();
      }, 1500);
    }
    return;
  }
  if (loginPollTimer !== null) {
    window.clearInterval(loginPollTimer);
    loginPollTimer = null;
  }
  if (pl && pl.started_at && pl.started_at !== lastNotifiedLoginTs) {
    if (pl.status === "completed" && pl.completed_account_label) {
      lastNotifiedLoginTs = pl.started_at;
      showToast(
        pl.updated_existing
          ? t("accLoginUpdatedToast", { label: pl.completed_account_label })
          : t("accLoginSuccessToast", { label: pl.completed_account_label }),
      );
    } else if (pl.status === "failed" && pl.error) {
      lastNotifiedLoginTs = pl.started_at;
      showToast(t("accLoginFailedToast", { reason: pl.error }), true);
    }
  }
}

async function fetchAccountPool(): Promise<boolean> {
  if (accountPoolInFlightPromise) {
    return accountPoolInFlightPromise;
  }
  const reqSeq = ++accountPoolReqSeq;
  accountPoolLoading = true;
  let triggeredQuotaRefresh = false;
  const run = (async (): Promise<boolean> => {
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_STATUS, arguments: {} });
    if (reqSeq !== accountPoolReqSeq) return false;
    const toolErr = extractToolError(res);
    if (toolErr) {
      accountPoolError = toolErr;
    } else {
      const data = extractStructuredPayload<AccountPoolPayload>(res);
      if (data) {
        const activeChanged = applyCommittedCodexAccountChange(data.active_account_id, data);
        accountPoolError = null;
        syncLoginPollingFromPool(data);
        syncCodexQuotaUnavailableBoundary();
        if (activeChanged && prefsData.codex_enabled) {
          triggeredQuotaRefresh = true;
          void fetchQuota(true);
        }
      }
    }
  } catch (err) {
    if (reqSeq !== accountPoolReqSeq) return false;
    accountPoolError = extractToolError(null, err) || "Unavailable";
  } finally {
    if (reqSeq === accountPoolReqSeq) {
      accountPoolLoading = false;
      renderHeaderPills();
      if ((activeDrawer === "accounts" || activeDrawer === "quota") && !isEditingDrawer()) renderDrawer();
    }
  }
  return triggeredQuotaRefresh;
  })();
  const tracked = run.finally(() => {
    if (accountPoolInFlightPromise === tracked) {
      accountPoolInFlightPromise = null;
    }
  });
  accountPoolInFlightPromise = tracked;
  return tracked;
}

async function fetchTiboStatus(force = false): Promise<void> {
  if (tiboChecking) {
    tiboPendingRefresh = true;
    tiboPendingForce = tiboPendingForce || force;
    return;
  }
  tiboChecking = true;
  if (activeDrawer === "quota") renderDrawer();
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_TIBO_STATUS, arguments: { force } });
    const data = extractStructuredPayload<TiboMonitorPayload>(res);
    if (data) {
      tiboData = data;
      renderTiboAlertBanner();
    }
  } catch {
    // Ignore transient monitor failures.
  } finally {
    tiboChecking = false;
    if (activeDrawer === "quota" && !isEditingDrawer()) renderDrawer();
    if (tiboPendingRefresh) {
      const nextForce = tiboPendingForce;
      tiboPendingRefresh = false;
      tiboPendingForce = false;
      void fetchTiboStatus(nextForce);
    }
  }
}

async function fetchPrefs(resetDraft = false, opts?: { force?: boolean }): Promise<void> {
  if (!resetDraft && !opts?.force && inFlightSessionSave) {
    return;
  }
  const sessionKey = hostBoundSessionKey;
  const gen = bindingGeneration;
  const inflightKey = `${gen}:${sessionKey || ""}:${resetDraft ? "1" : "0"}`;
  if (!resetDraft && !opts?.force && prefsInFlightPromise && prefsInFlightKey === inflightKey) {
    return prefsInFlightPromise;
  }
  const seq = ++prefsReqSeq;
  let syncedDraftFromServer = false;
  const run = (async () => {
  if (resetDraft) {
    prefsLoading = true;
    prefsLoadFailed = false;
    if (activeDrawer === "model") renderDrawer();
  }
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_GET_PREFS,
      arguments: sessionKey ? { session_key: sessionKey } : {},
    });
    if (seq !== prefsReqSeq || gen !== bindingGeneration || sessionKey !== hostBoundSessionKey) return;
    const data = extractStructuredPayload<UserPrefsPayload>(res);
    const returnedKey =
      typeof data?.session_key === "string" && data.session_key.trim() ? data.session_key.trim() : null;
    if (data && returnedKey !== (sessionKey || null)) {
      return;
    }
    if (data && !res?.isError) {
      const sameDraftSession = draftSessionKey === (sessionKey || null);
      if (!resetDraft && activeDrawer && sameDraftSession) {
        syncDraftFromDom();
      }
      const hadUnsavedLocalEdits = !resetDraft && prefsLoaded && sameDraftSession && hasActiveDrawerUnsavedChanges();
      const prevEnabled = prefsData.codex_enabled;
      prefsLoaded = true;
      prefsLoadFailed = false;
      prefsData = normalizePrefs(data);
      let switchedDefaultView = false;
      if (!hasAppliedDefaultView && !hasUserToggledView) {
        hasAppliedDefaultView = true;
        const desired: TelemetryViewMode = prefsData.sidebar_default_view === "session" ? "session" : "all";
        if (desired !== telemetryViewMode) {
          telemetryViewMode = desired;
          ++telemetryReqSeq;
          snapshot = null;
          displayedRecord = null;
          currentCwd = "";
          currentThreadId = "";
          liveCallId = null;
          liveStartMono = null;
          switchedDefaultView = true;
        }
      }
      if (resetDraft || !hadUnsavedLocalEdits) {
        draftPrefs = structuredClone(prefsData);
        draftSessionKey = sessionKey || null;
        syncedDraftFromServer = true;
      }
      renderHeaderPills();
      if (
        activeDrawer === "model" &&
        prefsData.codex_enabled &&
        (!modelList.length ||
          (prefsData.auto_primary_model && !modelList.some((m) => m.id === prefsData.auto_primary_model)) ||
          (prefsData.manual_model && !modelList.some((m) => m.id === prefsData.manual_model)))
      ) {
        void fetchModels(false);
      }
      if (switchedDefaultView || prefsData.codex_enabled !== prevEnabled) {
        renderState(true);
        if (switchedDefaultView) {
          void fetchTelemetry(true);
        }
      } else if (!snapshot) {
        void fetchTelemetry(false);
      }
      void syncConversationContext(prefsData);
    } else if (resetDraft) {
      prefsLoadFailed = true;
    }
  } catch {
    if (seq === prefsReqSeq && resetDraft) {
      prefsLoadFailed = true;
    }
  } finally {
    if (seq === prefsReqSeq) {
      prefsLoading = false;
      if (activeDrawer) {
        if (!syncedDraftFromServer && !resetDraft && !prefsLoadFailed) syncDraftFromDom();
        renderDrawer();
      }
      agyCtrl.render();
    }
  }
  })();
  prefsInFlightKey = inflightKey;
  const tracked = run.finally(() => {
    if (prefsInFlightPromise === tracked) {
      prefsInFlightPromise = null;
      prefsInFlightKey = null;
    }
  });
  prefsInFlightPromise = tracked;
  return tracked;
}

async function fetchModels(forceForEnable = false): Promise<void> {
  if (!forceForEnable && !prefsData.codex_enabled) return;
  const sessionKey = currentSessionKey;
  const reqSessionKey = sessionKey || "";
  const reqAccountId = currentActiveCodexAccountId();
  const inflightKey = `${reqSessionKey}:${reqAccountId}`;
  const existing = modelsInFlightByKey.get(inflightKey);
  if (existing) {
    return existing;
  }
  const reqSeq = ++modelsReqSeq;
  const run = (async () => {
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_MODELS,
        arguments: sessionKey ? { session_key: sessionKey } : {},
      });
      if (reqSeq !== modelsReqSeq) return;
      if ((currentSessionKey || "") !== reqSessionKey) return;
      const latestAccId = currentActiveCodexAccountId();
      if (reqAccountId && latestAccId && reqAccountId !== latestAccId) return;
      const data = extractStructuredPayload<ModelListPayload>(res);
      if (data?.models?.length) {
        modelList = data.models;
        modelListSessionKey = reqSessionKey;
        modelListAccountId = latestAccId || reqAccountId || null;
        if (activeDrawer === "model") {
          syncDraftFromDom();
          renderDrawer();
        }
      }
    } catch {
      // Ignore transient model list errors.
    }
  })();
  const tracked = run.finally(() => {
    if (modelsInFlightByKey.get(inflightKey) === tracked) {
      modelsInFlightByKey.delete(inflightKey);
    }
  });
  modelsInFlightByKey.set(inflightKey, tracked);
  return tracked;
}

async function savePrefs(
  payload: Record<string, unknown>,
  options: { accountOnly?: boolean; strategyOnly?: boolean; exhaustedOnly?: boolean; toastOnSuccess?: string } = {},
): Promise<boolean> {
  const seq = options.accountOnly ? prefsReqSeq : ++prefsReqSeq;
  const gen = bindingGeneration;
  const saveId = options.accountOnly ? 0 : ++latestSessionSaveId;
  const prevConfigSnapshot = captureConfigSyncSnapshot(prefsData);
  const targetKey = typeof payload.session_key === "string" && payload.session_key.trim() ? payload.session_key.trim() : null;
  const saveRecord = options.accountOnly ? null : { saveId, payload: structuredClone(payload), options, targetKey };
  if (saveRecord) {
    inFlightSessionSave = saveRecord;
    if (activeDrawer === "model" || activeDrawer === "accounts") renderDrawer();
  }
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_SET_PREFS, arguments: payload });
    if (saveRecord && inFlightSessionSave === saveRecord) {
      inFlightSessionSave = null;
    }
    if (!options.accountOnly && (seq !== prefsReqSeq || gen !== bindingGeneration)) {
      if (
        saveRecord &&
        saveRecord.saveId === latestSessionSaveId &&
        !saveRecord.payload.reset_session_override &&
        hostBoundSessionKey &&
        !hostBoundSessionKey.startsWith("conv-") &&
        hostBoundSessionKey !== suppressTempReplayForKey &&
        targetKey &&
        targetKey !== hostBoundSessionKey &&
        targetKey.startsWith("conv-")
      ) {
        // First-bind arrived while the latest temporary conv-* save was in flight:
        // replay onto the host-confirmed permanent key first, and only remove the temp key after permanent write succeeds.
        const replayedOk = await savePrefs({ ...saveRecord.payload, session_key: hostBoundSessionKey }, options);
        if (replayedOk) {
          await app
            .callServerTool({
              name: MCP_TOOLS.APP_SET_PREFS,
              arguments: { session_key: targetKey, reset_session_override: true },
            })
            .catch(() => {});
        }
        flushPendingInvocationAfterSave();
        return replayedOk;
      }
      if (activeDrawer === "model" || activeDrawer === "accounts") renderDrawer();
      flushPendingInvocationAfterSave();
      return false;
    }
    const data = extractStructuredPayload<UserPrefsPayload>(res);
    if (data && !res?.isError) {
      const normalized = normalizePrefs(data);
      let contextSynced = true;
      if (options.accountOnly) {
        prefsData.reset_credit_policy = structuredClone(normalized.reset_credit_policy);
        draftPrefs.reset_credit_policy = structuredClone(normalized.reset_credit_policy);
        prefsData.quota_guard_5h_min_remaining_percent = normalized.quota_guard_5h_min_remaining_percent;
        draftPrefs.quota_guard_5h_min_remaining_percent = normalized.quota_guard_5h_min_remaining_percent;
        prefsData.tibo_monitor_enabled = normalized.tibo_monitor_enabled;
        draftPrefs.tibo_monitor_enabled = normalized.tibo_monitor_enabled;
        prefsData.account_rotation_enabled = normalized.account_rotation_enabled;
        draftPrefs.account_rotation_enabled = normalized.account_rotation_enabled;
        prefsData.account_proactive_earliest_reset = normalized.account_proactive_earliest_reset;
        draftPrefs.account_proactive_earliest_reset = normalized.account_proactive_earliest_reset;
        void fetchQuota(false);
        void fetchTiboStatus(false);
        void fetchAccountPool();
      } else if (options.strategyOnly || options.exhaustedOnly) {
        prefsLoadFailed = false;
        prefsData = normalized;
        if (normalized.session_key && !(normalized.session_key.startsWith("conv-") && !normalized.has_session_override)) {
          hostBoundSessionKey = normalized.session_key;
          if (!currentSessionKey) {
            commitSessionKey(normalized.session_key, "explicit", { isHostConfirmed: true });
            if (telemetryViewMode === "session") {
              void fetchTelemetry();
            }
          }
        }
        if (options.strategyOnly) {
          draftPrefs.execution_bias = normalized.execution_bias;
          draftSessionKey = hostBoundSessionKey || null;
        }
        if (options.exhaustedOnly) {
          draftPrefs.quota_exhausted_behavior = normalized.quota_exhausted_behavior;
          draftSessionKey = hostBoundSessionKey || null;
        }
        pendingConfigSync = updatePendingConfigSync(
          pendingConfigSync,
          hostBoundSessionKey,
          prevConfigSnapshot,
          prefsData,
        );
        contextSynced = await syncConversationContext(prefsData);
        contextClearPending = !prefsData.has_session_override ? !contextSynced : false;
      } else {
        const keepRightDraft = hasUnsavedQuotaChanges();
        const savedRightDraft = keepRightDraft
          ? {
              quota_guard_5h_min_remaining_percent: draftPrefs.quota_guard_5h_min_remaining_percent,
              tibo_monitor_enabled: draftPrefs.tibo_monitor_enabled,
              reset_credit_policy: structuredClone(draftPrefs.reset_credit_policy),
            }
          : null;
        prefsLoadFailed = false;
        prefsData = normalized;
        if (normalized.session_key && !(normalized.session_key.startsWith("conv-") && !normalized.has_session_override)) {
          hostBoundSessionKey = normalized.session_key;
          if (!currentSessionKey) {
            commitSessionKey(normalized.session_key, "explicit", { isHostConfirmed: true });
            if (telemetryViewMode === "session") {
              void fetchTelemetry();
            }
          }
        }
        if (!normalized.has_session_override) {
          if (hostBoundSessionKey?.startsWith("conv-")) {
            if (currentSessionKey === hostBoundSessionKey) {
              currentSessionKey = null;
              onSidebarSessionIdentityChanged();
            }
            hostBoundSessionKey = null;
          }
        }
        draftPrefs = structuredClone(prefsData);
        draftSessionKey = hostBoundSessionKey || null;
        if (savedRightDraft) {
          draftPrefs.quota_guard_5h_min_remaining_percent = savedRightDraft.quota_guard_5h_min_remaining_percent;
          draftPrefs.tibo_monitor_enabled = savedRightDraft.tibo_monitor_enabled;
          draftPrefs.reset_credit_policy = savedRightDraft.reset_credit_policy;
        }
        pendingConfigSync = updatePendingConfigSync(
          pendingConfigSync,
          hostBoundSessionKey,
          prevConfigSnapshot,
          prefsData,
        );
        contextSynced = await syncConversationContext(prefsData);
        if (!prefsData.has_session_override) {
          contextClearPending = !contextSynced;
        } else {
          contextClearPending = false;
        }
        if (prefsData.codex_enabled && !modelList.length) {
          void fetchModels(true);
        }
      }
      renderHeaderPills();
      renderDrawer();
      renderState(true);
      if (!contextSynced) {
        showToast(t("sbContextBindFailed"));
        flushPendingInvocationAfterSave();
        return false;
      }
      showToast(options.toastOnSuccess || t("sbSavedToast"));
      flushPendingInvocationAfterSave();
      return true;
    } else {
      const errText = Array.isArray(res?.content)
        ? String((res.content[0] as { text?: string } | undefined)?.text || "")
        : "";
      if (activeDrawer === "model" || activeDrawer === "quota") renderDrawer();
      showToast(errText ? `${t("sbSaveFailed")}: ${errText.slice(0, 80)}` : t("sbSaveFailed"));
      flushPendingInvocationAfterSave();
      return false;
    }
  } catch (err) {
    if (saveRecord && inFlightSessionSave === saveRecord) {
      inFlightSessionSave = null;
      if (activeDrawer === "model" || activeDrawer === "accounts") renderDrawer();
    }
    flushPendingInvocationAfterSave();
    if (!options.accountOnly && seq !== prefsReqSeq) return false;
    const msg = err instanceof Error ? err.message : String(err || "");
    const hint = msg.toLowerCase().includes("unknown tool") || msg.toLowerCase().includes("not found")
      ? `${t("sbSaveFailed")} (请先刷新/重启 MCP Servers)`
      : msg ? `${t("sbSaveFailed")}: ${msg.slice(0, 80)}` : t("sbSaveFailed");
    showToast(hint);
    return false;
  }
}

function makeIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `reset-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

async function redeemResetCredit(): Promise<void> {
  if (redeemingCredit) return;
  syncDraftFromDom();
  if (!pendingRedeemKey) {
    savePendingRedeemKey(makeIdempotencyKey());
  }
  lastRedeemError = null;
  redeemingCredit = true;
  renderDrawer();
  try {
    const expectedAccId = confirmRedeemAccountId;
    if (!expectedAccId) {
      lastRedeemError = t("sbCreditRedeemError", { reason: t("quotaUnavailable") });
      showToast(lastRedeemError, true);
      return;
    }
    const args: Record<string, unknown> = {
      idempotency_key: pendingRedeemKey,
      expected_account_id: expectedAccId,
    };
    if (selectedCreditId) args.credit_id = selectedCreditId;
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_CONSUME_RESET_CREDIT,
      arguments: args,
    });
    const toolErr = extractToolError(res);
    if (toolErr) {
      lastRedeemError = t("sbCreditRedeemError", { reason: toolErr });
      if (/approval|denied|permission|unknown tool|invalid|account changed|mismatch/i.test(toolErr)) {
        savePendingRedeemKey(null);
        confirmRedeemAccountId = null;
      }
      showToast(lastRedeemError, true);
      return;
    }
    const data = extractStructuredPayload<ConsumeResetCreditPayload>(res);
    const activePoolAcc = accountPoolData?.active_account_id || null;
    const returnedQuotaAcc = data?.quota?.account_id || null;
    const quotaStillMatchesActive =
      !activePoolAcc || !returnedQuotaAcc || returnedQuotaAcc === activePoolAcc;
    if (data?.quota && quotaStillMatchesActive) {
      quotaReqSeq += 1;
      quotaData = data.quota;
    } else {
      await fetchQuota(true);
    }
    const outcome = data?.outcome || "";
    if (outcome === "reset") {
      savePendingRedeemKey(null);
      lastRedeemError = null;
      showToast(t("sbCreditOutcomeReset"));
    } else if (outcome === "nothingToReset") {
      savePendingRedeemKey(null);
      lastRedeemError = null;
      showToast(t("sbCreditOutcomeNothing"));
    } else if (outcome === "noCredit") {
      savePendingRedeemKey(null);
      lastRedeemError = null;
      showToast(t("sbCreditOutcomeNone"));
    } else if (outcome === "alreadyRedeemed") {
      savePendingRedeemKey(null);
      lastRedeemError = null;
      showToast(t("sbCreditOutcomeAlready"));
    } else {
      lastRedeemError = t("sbCreditRedeemError", { reason: outcome || "Unexpected empty response" });
      showToast(lastRedeemError, true);
    }
  } catch (err) {
    const reason = extractToolError(null, err) || t("refreshFailed");
    lastRedeemError = t("sbCreditRedeemError", { reason });
    if (/approval|denied|permission|unknown tool|not found|rejected/i.test(reason)) {
      savePendingRedeemKey(null);
    }
    showToast(lastRedeemError, true);
  } finally {
    redeemingCredit = false;
    confirmResetOpen = false;
    renderHeaderPills();
    renderDrawer();
  }
}

root.addEventListener("input", () => {
  if (activeDrawer) {
    syncDraftFromDom();
    if (activeDrawer === "model") renderEffectiveStatusBar();
  }
}, { signal: lifecycleAbort.signal });

root.addEventListener("change", (event) => {
  const target = event.target as HTMLInputElement | HTMLSelectElement | null;
  if (!target) return;
  syncDraftFromDom();
  if (target.dataset.accRotChk === "sb") {
    void savePrefs({ account_rotation_enabled: (target as HTMLInputElement).checked }, { accountOnly: true });
    return;
  }
  if (target.dataset.accPri === "sb") {
    const accId = target.dataset.accId;
    const pri = Math.max(1, Math.min(99, Math.round(Number(target.value)) || 1));
    if (accId) {
      accountBusy = true;
      renderDrawer();
      void (async () => {
        try {
          const res = await app.callServerTool({
            name: MCP_TOOLS.CODEX_APP_ACCOUNTS_REMOVE,
            arguments: { account_id: accId, priority: pri },
          });
          const err = extractToolError(res);
          if (err) showToast(err, true);
          else {
            const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
            if (data?.pool) {
              accountPoolReqSeq += 1;
              accountPoolData = data.pool;
            }
            showToast(t("accPriorityUpdatedToast"));
          }
        } catch (err) {
          showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
        } finally {
          accountBusy = false;
          renderHeaderPills();
          renderDrawer();
        }
      })();
    }
    return;
  }
  if (target.id === "sb-auto-credit-chk" || target.id === "sb-tibo-enable-chk") {
    renderDrawer();
    return;
  }
  if (target.dataset.rcScPri === "sb") {
    sortResetScenariosByPriority(draftPrefs.reset_credit_policy.scenarios);
    renderDrawer();
    return;
  }
  if (target.dataset.rcCondPri === "sb") {
    const sIdx = Number(target.dataset.scIdx);
    const sc = draftPrefs.reset_credit_policy.scenarios[sIdx];
    if (sc) {
      sortResetConditionsByPriority(sc.conditions);
      renderDrawer();
    }
    return;
  }
  if (target.dataset.rcMetric === "sb") {
    const sIdx = Number(target.dataset.scIdx);
    const cIdx = Number(target.dataset.condIdx);
    const sc = draftPrefs.reset_credit_policy.scenarios[sIdx];
    if (sc && sc.conditions[cIdx]) {
      sc.conditions[cIdx] = defaultConditionForMetric(target.value as ResetCreditMetric, sc.conditions[cIdx].priority);
      renderDrawer();
    }
    return;
  }
  if (target.id === "sb-manual-model") {
    const supported = getSupportedEfforts(target.value);
    if (draftPrefs.manual_reasoning_effort && !supported.includes(draftPrefs.manual_reasoning_effort)) {
      draftPrefs.manual_reasoning_effort = supported[0] || "medium";
    }
    renderDrawer();
  } else if (target.id === "sb-auto-primary" || target.id === "sb-auto-review") {
    const primaryEfforts = getSupportedEfforts(draftPrefs.auto_primary_model);
    const revEfforts = getSupportedEfforts(draftPrefs.auto_review_model || draftPrefs.auto_primary_model);
    if (!primaryEfforts.includes(draftPrefs.auto_effort_by_stage.plan)) {
      draftPrefs.auto_effort_by_stage.plan = primaryEfforts[0] || "medium";
    }
    if (!primaryEfforts.includes(draftPrefs.auto_effort_by_stage.execute)) {
      draftPrefs.auto_effort_by_stage.execute = primaryEfforts[0] || "high";
    }
    if (!revEfforts.includes(draftPrefs.auto_effort_by_stage.review)) {
      draftPrefs.auto_effort_by_stage.review = revEfforts[0] || "medium";
    }
    renderDrawer();
  } else if (activeDrawer === "model" || activeDrawer === "quota") {
    renderDrawer();
    renderEffectiveStatusBar();
  }
}, { signal: lifecycleAbort.signal });

root.addEventListener("click", async (event) => {
  const button = (event.target as HTMLElement).closest("button");
  if (!button) return;

  if (button.hasAttribute("data-toggle-lang")) {
    toggleLang();
    return;
  }
  if (button.dataset.agyAction) {
    await agyCtrl.handleClick(button);
    return;
  }
  if (button.dataset.qdAction) {
    await quotaDecisionsCtrl.handleClick(button);
    return;
  }
  if (button.hasAttribute("data-sb-auto-credit-details")) {
    syncDraftFromDom();
    sbAutoCreditDetailsOpen = !sbAutoCreditDetailsOpen;
    renderDrawer();
    return;
  }
  if (button.hasAttribute("data-sb-auto-credit-toggle")) {
    syncDraftFromDom();
    draftPrefs.reset_credit_policy.allow_model_auto_use = !draftPrefs.reset_credit_policy.allow_model_auto_use;
    renderDrawer();
    return;
  }
  if (button.hasAttribute("data-sb-tibo-details")) {
    syncDraftFromDom();
    sbTiboDetailsOpen = !sbTiboDetailsOpen;
    renderDrawer();
    return;
  }
  if (button.hasAttribute("data-sb-tibo-toggle")) {
    syncDraftFromDom();
    draftPrefs.tibo_monitor_enabled = !(draftPrefs.tibo_monitor_enabled !== false);
    renderDrawer();
    return;
  }
  if (button.dataset.codexAutoDetails === "sb") {
    codexAutoDetailsOpen = !codexAutoDetailsOpen;
    renderDrawer();
    return;
  }
  if (button.dataset.codexWarmupDetails === "sb") {
    if (codexWarmupDetailsOpen) {
      const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
      warmupDraft = collectWarmupDraftFromDom(root, "sb", base).draft;
    }
    codexWarmupDetailsOpen = !codexWarmupDetailsOpen;
    renderDrawer();
    return;
  }
  if (button.dataset.codexAutoToggle === "sb") {
    if (accountBusy) return;
    accountBusy = true;
    renderDrawer();
    try {
      const next = !(prefsData.account_rotation_enabled !== false);
      await savePrefs(
        { account_rotation_enabled: next, account_proactive_earliest_reset: next },
        { accountOnly: true, toastOnSuccess: t("agyToastAutoSaved") },
      );
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.dataset.codexWarmupToggle === "sb") {
    if (warmupSaving || warmupRunning) return;
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft, invalidTime } = collectWarmupDraftFromDom(root, "sb", base);
    const nextEnabled = !draft.enabled;
    if (nextEnabled && invalidTime) {
      showToast(t("codexWarmupInvalidTime"), true);
      return;
    }
    if (nextEnabled && draft.account_scope === "selected" && draft.account_ids.length === 0) {
      draft.account_ids = (accountPoolData?.accounts || []).filter((a) => a.enabled).map((a) => a.id);
    }
    const nextCfg: DailyWarmupConfig = { ...draft, enabled: nextEnabled };
    warmupDraft = nextCfg;
    warmupSaving = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_WARMUP,
        arguments: { action: "configure", ...nextCfg },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const payload = extractStructuredPayload<{ pool?: AccountPoolPayload; warmup?: { config?: DailyWarmupConfig } }>(res);
        if (payload?.pool) accountPoolData = payload.pool;
        if (payload?.warmup?.config) warmupDraft = normalizeWarmupDraft(payload.warmup.config);
        showToast(nextEnabled ? t("codexWarmupSavedToast") : t("codexWarmupDisabledToast"));
      }
    } finally {
      warmupSaving = false;
      renderDrawer();
    }
    return;
  }
  if (button.dataset.codexWarmupAddSlot === "sb") {
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft } = collectWarmupDraftFromDom(root, "sb", base);
    if (draft.times.length < 6) {
      draft.times = [...draft.times, nextSuggestedWarmupSlot(draft.times)].sort();
      warmupDraft = draft;
      renderDrawer();
    }
    return;
  }
  if (button.dataset.codexWarmupDelSlot === "sb") {
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft } = collectWarmupDraftFromDom(root, "sb", base);
    const idx = Number(button.dataset.slotIdx);
    if (draft.times.length > 1 && Number.isInteger(idx) && idx >= 0 && idx < draft.times.length) {
      draft.times = draft.times.filter((_, i) => i !== idx);
      warmupDraft = draft;
      renderDrawer();
    }
    return;
  }
  if (button.dataset.codexWarmupScope === "sb") {
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft } = collectWarmupDraftFromDom(root, "sb", base);
    const nextScope = button.dataset.scope === "selected" ? "selected" : "all";
    draft.account_scope = nextScope;
    if (nextScope === "selected" && draft.account_ids.length === 0) {
      draft.account_ids = (accountPoolData?.accounts || []).filter((a) => a.enabled).map((a) => a.id);
    }
    warmupDraft = draft;
    renderDrawer();
    return;
  }
  if (button.dataset.codexWarmupSave === "sb") {
    if (warmupSaving || warmupRunning) return;
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft, invalidTime } = collectWarmupDraftFromDom(root, "sb", base);
    if (invalidTime) {
      showToast(t("codexWarmupInvalidTime"), true);
      return;
    }
    if (draft.account_scope === "selected" && draft.account_ids.length === 0) {
      showToast(t("codexWarmupSelectAccountErr"), true);
      return;
    }
    warmupDraft = draft;
    warmupSaving = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_WARMUP,
        arguments: { action: "configure", ...draft },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const payload = extractStructuredPayload<{ pool?: AccountPoolPayload; warmup?: { config?: DailyWarmupConfig } }>(res);
        if (payload?.pool) accountPoolData = payload.pool;
        if (payload?.warmup?.config) warmupDraft = normalizeWarmupDraft(payload.warmup.config);
        showToast(draft.enabled ? t("codexWarmupSavedToast") : t("codexWarmupDisabledToast"));
      }
    } finally {
      warmupSaving = false;
      renderDrawer();
    }
    return;
  }
  if (button.dataset.codexWarmupRun === "sb") {
    if (warmupRunning || warmupSaving) return;
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft } = collectWarmupDraftFromDom(root, "sb", base);
    const targetIds = draft.account_scope === "selected" && draft.account_ids.length > 0 ? draft.account_ids : undefined;
    warmupRunning = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_WARMUP,
        arguments: targetIds ? { action: "run_now", account_ids: targetIds } : { action: "run_now" },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const payload = extractStructuredPayload<{ pool?: AccountPoolPayload; batch?: { succeeded?: number; total?: number } }>(res);
        if (payload?.pool) accountPoolData = payload.pool;
        await fetchQuota(true);
        showToast(t("codexWarmupRunDoneToast", { ok: payload?.batch?.succeeded ?? 0, total: payload?.batch?.total ?? 0 }));
      }
    } finally {
      warmupRunning = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.dataset.codexBufferSave === "sb") {
    if (accountBusy) return;
    const input = root.querySelector<HTMLInputElement>('[data-codex-buffer-input="sb"]');
    const rawStr = (input?.value ?? "").trim();
    const raw = rawStr === "" ? Number.NaN : Number(rawStr);
    if (!Number.isFinite(raw) || raw < 0 || raw > 50) {
      showToast(t("agyToastAutoFailed"), true);
      return;
    }
    accountBusy = true;
    renderDrawer();
    try {
      await savePrefs(
        { quota_guard_5h_min_remaining_percent: raw },
        { accountOnly: true, toastOnSuccess: t("agyToastAutoSaved") },
      );
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.dataset.codexExhaustedFix === "sb") {
    if (inFlightSessionSave) return;
    const sessionKey = hostBoundSessionKey || generateSessionKey();
    await savePrefs(
      { session_key: sessionKey, quota_exhausted_behavior: "ask_user" },
      { exhaustedOnly: true, toastOnSuccess: t("sbExhaustedSwitchedToAskToast") },
    );
    return;
  }
  if (button.id === "sb-reload-panel") {
    triggerButtonSpin(button);
    let uiReloadStatus: "hot" | "up_to_date" | "unsupported" = "unsupported";
    try {
      const firstRes = await app.callServerTool({
        name: MCP_TOOLS.APP_HEALTH,
        arguments: { ui_bundle: "sidebar", chunk_index: 0 },
      });
      if (!firstRes?.isError) {
        const first = extractStructuredPayload<HotReloadChunkPayload>(firstRes);
        const loadedHash = hotWin.__CODEX_SIDEBAR_HASH__ || currentBuildHash;
        const firstCheck = inspectHotReloadFirstChunk(first, loadedHash);
        if (firstCheck.status === "up_to_date") {
          uiReloadStatus = "up_to_date";
        } else if (firstCheck.status === "needs_reload") {
          const restPayloads: Array<HotReloadChunkPayload | null> = [];
          if (firstCheck.totalChunks > 1) {
            const rest = await Promise.all(
              Array.from({ length: firstCheck.totalChunks - 1 }, (_, i) =>
                app.callServerTool({
                  name: MCP_TOOLS.APP_HEALTH,
                  arguments: { ui_bundle: "sidebar", chunk_index: i + 1 },
                }),
              ),
            );
            for (const r of rest) {
              if (r?.isError) {
                throw new Error("UI bundle chunk request failed");
              }
              restPayloads.push(extractStructuredPayload<HotReloadChunkPayload>(r));
            }
          }
          const assembled = assembleVerifiedHotReloadBundle(first, restPayloads);
          if (!assembled.ok) {
            throw new Error("Inconsistent or incomplete UI bundle chunk");
          }
          cleanupSidebarLifecycle();
          hotWin.__CODEX_SIDEBAR_HASH__ = assembled.buildHash;
          hotWin.__CODEX_SIDEBAR_HOT__ = {
            app,
            hostContext: app.getHostContext(),
            sessionKey: currentSessionKey,
            hostBoundSessionKey,
            sessionBindingMode,
            pendingConfigSync,
            pageBootMs,
            lastSeenActivationSeq,
            lastSeenSyncSeq,
            lastSeenInvocationSeq,
            activeDrawer,
            telemetryViewMode,
            hasUserToggledView,
            reloaded: true,
          };
          document.querySelectorAll('script[data-sb-hot="1"]').forEach((el) => el.remove());
          const script = document.createElement("script");
          script.type = "module";
          script.dataset.sbHot = "1";
          script.textContent = assembled.code;
          document.body.appendChild(script);
          return;
        }
      }
    } catch {
      uiReloadStatus = "unsupported";
    }
    mountShell();
    const reloadTasks: Array<Promise<unknown>> = [
      fetchPrefs(false),
      fetchTelemetry(),
      fetchQuota(true),
      fetchAccountPool(),
      fetchTiboStatus(true),
    ];
    if (activeDrawer === "model") {
      reloadTasks.push(fetchModels(false));
    }
    await Promise.allSettled(reloadTasks);
    renderHeaderPills();
    renderTiboAlertBanner();
    renderDrawer();
    renderState(true);
    showToast(uiReloadStatus === "up_to_date" ? t("sbReloadDataOnlyToast") : t("sbReloadNeedReopenToast"));
    return;
  }
  if (button.dataset.openUrl) {
    await openExternalLink(app, button.dataset.openUrl);
    return;
  }
  if (button.dataset.accCopyUrl) {
    await copyWithFeedback(button.dataset.accCopyUrl, t("accLoginCopyUrl"));
    flashCopyButton(button);
    return;
  }
  if (button.dataset.accBrowserLogin === "sb") {
    accountBusy = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_ACCOUNTS_IMPORT,
        arguments: { browser_login: true },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
        if (data?.pool) {
          accountPoolReqSeq += 1;
          accountPoolData = data.pool;
          syncLoginPollingFromPool(data.pool);
        }
        showToast(t("accLoginStartedToast"));
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.dataset.accLoginCancel === "sb") {
    accountBusy = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_ACCOUNTS_IMPORT,
        arguments: { cancel_login: true },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
        if (data?.pool) {
          accountPoolReqSeq += 1;
          accountPoolData = data.pool;
          syncLoginPollingFromPool(data.pool);
        }
        showToast(t("accLoginCancelledToast"));
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.dataset.accRefresh === "sb") {
    triggerButtonSpin(button);
    await Promise.allSettled([fetchQuota(true), fetchAccountPool()]);
    showToast(t("updated"));
    return;
  }
  if (button.dataset.accBest === "sb") {
    accountBusy = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_SWITCH, arguments: { account_id: "__best__" } });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ active_account?: { label?: string }; pool?: AccountPoolPayload }>(res);
        accountPoolReqSeq += 1;
        applyCommittedCodexAccountChange(data?.pool?.active_account_id, data?.pool);
        showToast(t("accSwitchedBestToast", { label: data?.active_account?.label || "" }));
        await fetchQuota(true);
        await fetchAccountPool();
        if (prefsData.codex_enabled && activeDrawer !== "model") {
          void fetchModels(true);
        }
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("refreshFailed"), true);
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.dataset.accSwitch === "sb") {
    const accId = button.dataset.accId;
    if (!accId) return;
    accountBusy = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_SWITCH, arguments: { account_id: accId } });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ active_account?: { label?: string }; pool?: AccountPoolPayload }>(res);
        accountPoolReqSeq += 1;
        applyCommittedCodexAccountChange(data?.pool?.active_account_id || accId, data?.pool);
        showToast(t("accSwitchedToast", { label: data?.active_account?.label || accId }));
        await fetchQuota(true);
        if (prefsData.codex_enabled && activeDrawer !== "model") {
          void fetchModels(true);
        }
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("refreshFailed"), true);
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.dataset.accRemove === "sb") {
    const accId = button.dataset.accId;
    if (!accId) return;
    accountBusy = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_REMOVE, arguments: { account_id: accId } });
      const err = extractToolError(res);
      if (err) showToast(err, true);
      else {
        const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
        let activeChanged = false;
        if (data?.pool) {
          accountPoolReqSeq += 1;
          activeChanged = applyCommittedCodexAccountChange(data.pool.active_account_id, data.pool);
        }
        showToast(t("accRemovedToast"));
        if (activeChanged) {
          await fetchQuota(true);
          if (prefsData.codex_enabled && activeDrawer !== "model") {
            void fetchModels(true);
          }
        }
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.id === "sb-tibo-check-now") {
    triggerButtonSpin(button);
    if (quotaData?.mode !== "api_key") {
      await fetchQuota(true);
    }
    await fetchTiboStatus(true);
    showToast(t("updated"));
    return;
  }
  if (button.dataset.tiboDismiss) {
    const postId = button.dataset.tiboDismiss;
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_TIBO_DISMISS, arguments: { post_id: postId } });
      const data = extractStructuredPayload<TiboMonitorPayload>(res);
      if (data) tiboData = data;
      renderTiboAlertBanner();
      if (activeDrawer === "quota") renderDrawer();
    } catch {
      showToast(t("refreshFailed"));
    }
    return;
  }
  if (button.id === "sb-clear-pending-redeem") {
    savePendingRedeemKey(null);
    lastRedeemError = null;
    renderDrawer();
    return;
  }
  if (button.dataset.rcAddSc === "sb") {
    syncDraftFromDom();
    const list = draftPrefs.reset_credit_policy.scenarios;
    if (list.length < 12) {
      list.push({
        id: `sc-${Date.now().toString(36)}`,
        name: "",
        enabled: true,
        priority: 1,
        conditions: [defaultConditionForMetric("primary_remaining_percent", 1)],
      });
      renderDrawer();
    }
    return;
  }
  if (button.dataset.rcPreset && button.dataset.rcPrefix === "sb") {
    syncDraftFromDom();
    const list = draftPrefs.reset_credit_policy.scenarios;
    if (list.length < 12) {
      if (button.dataset.rcPreset === "5h") {
        list.push({
          id: `sc-5h-${Date.now().toString(36)}`,
          name: "5h",
          enabled: true,
          priority: 1,
          conditions: [{ metric: "primary_remaining_percent", op: "lte", value: 0, priority: 1 }],
        });
      } else {
        list.push({
          id: `sc-7d-${Date.now().toString(36)}`,
          name: "7d",
          enabled: true,
          priority: 1,
          conditions: [
            { metric: "secondary_remaining_percent", op: "lte", value: 10, priority: 1 },
            { metric: "hours_to_weekly_reset", op: "lte", value: 24, priority: 2 },
          ],
        });
      }
      renderDrawer();
    }
    return;
  }
  if (button.dataset.rcDelSc === "sb") {
    syncDraftFromDom();
    const sIdx = Number(button.dataset.scIdx);
    const list = draftPrefs.reset_credit_policy.scenarios;
    if (list.length > 1 && sIdx >= 0 && sIdx < list.length) {
      list.splice(sIdx, 1);
      renderDrawer();
    }
    return;
  }
  if (button.dataset.rcAddCond === "sb") {
    syncDraftFromDom();
    const sIdx = Number(button.dataset.scIdx);
    const sc = draftPrefs.reset_credit_policy.scenarios[sIdx];
    if (sc && sc.conditions.length < 8) {
      const used = new Set(sc.conditions.map((c) => c.metric));
      const order: ResetCreditMetric[] = [
        "primary_remaining_percent",
        "secondary_remaining_percent",
        "hours_to_weekly_reset",
        "hours_to_5h_reset",
        "ordinary_usage_blocked",
        "reset_credits_available",
      ];
      const nextMetric = order.find((m) => !used.has(m)) || "primary_remaining_percent";
      sc.conditions.push(defaultConditionForMetric(nextMetric));
      renderDrawer();
    }
    return;
  }
  if (button.dataset.rcDelCond === "sb") {
    syncDraftFromDom();
    const sIdx = Number(button.dataset.scIdx);
    const cIdx = Number(button.dataset.condIdx);
    const sc = draftPrefs.reset_credit_policy.scenarios[sIdx];
    if (sc && sc.conditions.length > 1 && cIdx >= 0 && cIdx < sc.conditions.length) {
      sc.conditions.splice(cIdx, 1);
      renderDrawer();
    }
    return;
  }
  if (button.dataset.viewMode) {
    const nextMode: TelemetryViewMode = button.dataset.viewMode === "all" ? "all" : "session";
    hasUserToggledView = true;
    hasAppliedDefaultView = true;
    let clearedDismissed = false;
    if (nextMode === "all" && dismissedRecordId) {
      dismissedRecordId = null;
      saveSessionStorageKey("codex_mcp_dismissed_record_id", null);
      clearedDismissed = true;
    }
    if (nextMode !== telemetryViewMode) {
      telemetryViewMode = nextMode;
      bumpBindingGeneration(true);
      void persistSidebarDefaultView(nextMode);
      renderState(true);
      void fetchTelemetry(true);
      refreshQuotaDecisionsScoped(true);
      if (!currentSessionKey) {
        void syncConversationContext(prefsData);
      }
    } else if (nextMode === "all" && !snapshot) {
      void fetchTelemetry(true);
    } else if (clearedDismissed) {
      renderState(true);
    }
    return;
  }
  if (button.id === "sb-agy-alert-open") {
    if (!(await confirmDiscardSidebarChanges())) return;
    activeDrawer = "agy";
    confirmResetOpen = false;
    draftPrefs = structuredClone(prefsData);
    draftSessionKey = hostBoundSessionKey || null;
    renderHeaderPills();
    renderDrawer();
    void agyCtrl.fetchOverview(false);
    return;
  }
  if (button.dataset.codexTab) {
    const nextTab = button.dataset.codexTab === "quota" ? "quota" : "accounts";
    if (activeDrawer !== nextTab) {
      if (!(await confirmDiscardSidebarChanges())) return;
      activeDrawer = nextTab;
      confirmResetOpen = false;
      draftPrefs = structuredClone(prefsData);
      renderHeaderPills();
      renderDrawer();
      if (shouldAutoRefreshQuota(quotaData)) {
        void fetchQuota(isQuotaResetPassed(quotaData)).then(() => fetchAccountPool());
      } else {
        void fetchAccountPool();
      }
    }
    return;
  }
  if (button.dataset.drawer) {
    if (!(await confirmDiscardSidebarChanges())) return;
    const next = button.dataset.drawer as "accounts" | "agy" | "quota" | "model";
    if (next === "accounts") {
      activeDrawer = activeDrawer === "accounts" || activeDrawer === "quota" ? null : "accounts";
    } else {
      activeDrawer = activeDrawer === next ? null : next;
    }
    confirmResetOpen = false;
    draftPrefs = structuredClone(prefsData);
    draftSessionKey = hostBoundSessionKey || null;
    renderHeaderPills();
    renderDrawer();
    if (activeDrawer === "agy") {
      void agyCtrl.fetchOverview(false);
    }
    if (activeDrawer === "accounts" || activeDrawer === "quota") {
      if (shouldAutoRefreshQuota(quotaData)) {
        void fetchQuota(isQuotaResetPassed(quotaData)).then(() => fetchAccountPool());
      } else {
        void fetchAccountPool();
      }
    }
    if (activeDrawer === "model") {
      void fetchSidebarProfiles();
      void fetchPrefs(false).then(() => {
        const activeAcc = currentActiveCodexAccountId();
        const activeSession = currentSessionKey || "";
        if (
          !modelList.length ||
          modelListSessionKey !== activeSession ||
          Boolean(modelListAccountId && activeAcc && modelListAccountId !== activeAcc) ||
          (prefsData.auto_primary_model && !modelList.some((m) => m.id === prefsData.auto_primary_model)) ||
          (prefsData.manual_model && !modelList.some((m) => m.id === prefsData.manual_model))
        ) {
          void fetchModels(true);
        }
      });
    }
    return;
  }
  if (button.id === "sb-codex-toggle") {
    if (inFlightSessionSave) return;
    const quotaUnavailable = isSidebarCodexQuotaUnavailable();
    const nextEnabled = prefsData.codex_enabled !== true;
    if (quotaUnavailable && nextEnabled) {
      showToast(t("sbCodexQuotaUnavailableToast"), true);
      activeDrawer = "accounts";
      renderHeaderPills();
      renderDrawer();
      return;
    }
    const globalEnabled = prefsData.global_codex_enabled === true;
    if (hostBoundSessionKey?.startsWith("conv-") && nextEnabled === globalEnabled) {
      await savePrefs(
        { session_key: hostBoundSessionKey, reset_session_override: true },
        { toastOnSuccess: nextEnabled ? t("sbCodexSwitchedOnToast") : t("sbCodexSwitchedOffToast") },
      );
      return;
    }
    const sessionKey = hostBoundSessionKey || generateSessionKey();
    const saved = await savePrefs(
      { session_key: sessionKey, codex_enabled: nextEnabled },
      { toastOnSuccess: nextEnabled ? t("sbCodexSwitchedOnToast") : t("sbCodexSwitchedOffToast") },
    );
    if (saved && nextEnabled) {
      void fetchQuota(false);
      if (!modelList.length) void fetchModels(true);
    }
    return;
  }
  if (button.id === "sb-discard-model-prefs") {
    draftPrefs.codex_enabled = prefsData.codex_enabled;
    draftPrefs.default_profile = prefsData.default_profile;
    draftPrefs.execution_bias = prefsData.execution_bias;
    draftPrefs.default_autonomy = prefsData.default_autonomy;
    draftPrefs.quota_elasticity = structuredClone(prefsData.quota_elasticity);
    draftPrefs.quota_exhausted_behavior = prefsData.quota_exhausted_behavior;
    draftPrefs.handback_wrapup_owner = prefsData.handback_wrapup_owner;
    draftPrefs.codex_wrapup_reserve_percent = prefsData.codex_wrapup_reserve_percent;
    draftPrefs.mode = prefsData.mode;
    draftPrefs.manual_model = prefsData.manual_model;
    draftPrefs.manual_reasoning_effort = prefsData.manual_reasoning_effort;
    draftPrefs.auto_primary_model = prefsData.auto_primary_model;
    draftPrefs.auto_review_model = prefsData.auto_review_model;
    draftPrefs.auto_effort_by_stage = structuredClone(prefsData.auto_effort_by_stage);
    draftPrefs.block_high_cost_models = prefsData.block_high_cost_models;
    draftPrefs.orchestration_note = prefsData.orchestration_note;
    renderDrawer();
    return;
  }
  if (button.id === "sb-discard-credit-policy") {
    draftPrefs.quota_guard_5h_min_remaining_percent = prefsData.quota_guard_5h_min_remaining_percent;
    draftPrefs.tibo_monitor_enabled = prefsData.tibo_monitor_enabled;
    draftPrefs.reset_credit_policy = structuredClone(prefsData.reset_credit_policy);
    renderDrawer();
    return;
  }
  if (button.hasAttribute("data-close-drawer")) {
    if (!(await confirmDiscardSidebarChanges())) return;
    activeDrawer = null;
    confirmResetOpen = false;
    draftPrefs = structuredClone(prefsData);
    draftSessionKey = hostBoundSessionKey || null;
    renderHeaderPills();
    renderDrawer();
    return;
  }
  if (button.dataset.setBias) {
    syncDraftFromDom();
    draftPrefs.execution_bias = normalizeExecutionBias(button.dataset.setBias);
    renderDrawer();
    return;
  }
  if (button.dataset.setAutonomy) {
    syncDraftFromDom();
    draftPrefs.default_autonomy = normalizeAutonomyLevel(button.dataset.setAutonomy);
    renderDrawer();
    return;
  }
  if (button.dataset.setElastic) {
    syncDraftFromDom();
    const cur = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    draftPrefs.quota_elasticity = normalizeQuotaElasticity({ enabled: cur.enabled, mode: button.dataset.setElastic });
    renderDrawer();
    return;
  }
  if (button.dataset.setExhausted) {
    syncDraftFromDom();
    draftPrefs.quota_exhausted_behavior = normalizeExhaustedBehavior(button.dataset.setExhausted);
    renderDrawer();
    return;
  }
  if (button.dataset.setWrapup) {
    syncDraftFromDom();
    draftPrefs.handback_wrapup_owner = normalizeWrapupOwner(button.dataset.setWrapup);
    renderDrawer();
    return;
  }
  if (button.dataset.setMode) {
    syncDraftFromDom();
    draftPrefs.mode = button.dataset.setMode === "manual" ? "manual" : "auto";
    renderDrawer();
    return;
  }
  if (button.id === "sb-refresh-quota") {
    triggerButtonSpin(button);
    await fetchQuota(true);
    await fetchAccountPool();
    showToast(t("updated"));
    return;
  }
  if (button.id === "sb-open-redeem") {
    const resolvedAccId =
      typeof quotaData?.account_id === "string" && quotaData.account_id.trim()
        ? quotaData.account_id.trim()
        : null;
    if (!resolvedAccId) {
      showToast(t("quotaUnavailable"), true);
      return;
    }
    confirmResetOpen = true;
    confirmRedeemAccountId = resolvedAccId;
    renderDrawer();
    return;
  }
  if (button.id === "sb-cancel-redeem") {
    confirmResetOpen = false;
    renderDrawer();
    return;
  }
  if (button.id === "sb-confirm-redeem") {
    await redeemResetCredit();
    return;
  }
  if (button.id === "sb-save-credit-policy") {
    if (!prefsLoaded || prefsLoading || prefsLoadFailed) return;
    syncDraftFromDom();
    const pol = draftPrefs.reset_credit_policy;
    const reserve = Number(pol.min_reset_credits_reserve);
    const scenarios = pol.scenarios.map((sc, idx) => ({
      id: sc.id || `sc-${idx + 1}`,
      name: (sc.name || "").trim(),
      enabled: sc.enabled !== false,
      priority: Math.max(1, Math.min(99, Math.round(Number(sc.priority ?? 1)) || 1)),
      conditions: sc.conditions.map((c) => ({
        metric: c.metric,
        op: c.op,
        value: Number(c.value),
        priority: Math.max(1, Math.min(99, Math.round(Number(c.priority ?? 1)) || 1)),
      })),
    }));
    const validScenarios =
      scenarios.length > 0 &&
      scenarios.every(
        (sc) =>
          sc.conditions.length > 0 &&
          sc.conditions.every((c) => Number.isFinite(c.value) && c.value >= 0 && c.value <= 1000),
      );
    if (!validScenarios || !Number.isFinite(reserve) || reserve < 0 || reserve > 20) {
      showToast(t("sbScenarioEmptyErr"));
      return;
    }
    await savePrefs(
      {
        tibo_monitor_enabled: draftPrefs.tibo_monitor_enabled !== false,
        reset_credit_policy: {
          allow_model_auto_use: Boolean(pol.allow_model_auto_use),
          min_reset_credits_reserve: Math.round(reserve),
          scenarios,
        },
      },
      { accountOnly: true },
    );
    return;
  }
  if (button.id === "sb-reset-session-prefs") {
    if (prefsLoading || prefsLoadFailed) return;
    if (!(await confirmDiscardSidebarChanges())) return;
    if (!hostBoundSessionKey) {
      if (contextClearPending) {
        const cleared = await syncConversationContext(prefsData);
        contextClearPending = !cleared;
        renderDrawer();
        showToast(cleared ? t("sbResetSessionDone") : t("sbContextBindFailed"));
      }
      return;
    }
    await savePrefs(
      { session_key: hostBoundSessionKey, reset_session_override: true },
      { toastOnSuccess: t("sbResetSessionDone") },
    );
    return;
  }
  if (button.id === "sb-save-model-prefs") {
    if (inFlightSessionSave || prefsLoading) return;
    if (hostBoundSessionKey && draftSessionKey !== hostBoundSessionKey) return;
    ++prefsReqSeq;
    prefsLoading = false;
    prefsLoadFailed = false;
    renderViewControls();
    const sessionKey = hostBoundSessionKey || generateSessionKey();
    syncDraftFromDom();
    const effectiveEnabled = prefsData.codex_enabled === true;
    const defaultProfile = normalizeDefaultProfile(draftPrefs.default_profile);
    const executionBias = normalizeExecutionBias(draftPrefs.execution_bias);
    const defaultAutonomy = normalizeAutonomyLevel(draftPrefs.default_autonomy);
    const quotaElasticity = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    const exhaustedBehavior = normalizeExhaustedBehavior(draftPrefs.quota_exhausted_behavior);
    const wrapupOwner = normalizeWrapupOwner(draftPrefs.handback_wrapup_owner);
    const wrapupReserve = normalizeWrapupReservePct(draftPrefs.codex_wrapup_reserve_percent);
    if (draftPrefs.mode === "manual") {
      const m = (document.getElementById("sb-manual-model") as HTMLSelectElement | null)?.value || "gpt-6.2-sol";
      const e = (document.getElementById("sb-manual-effort") as HTMLSelectElement | null)?.value || "medium";
      await savePrefs({
        session_key: sessionKey,
        codex_enabled: effectiveEnabled,
        default_profile: defaultProfile,
        execution_bias: executionBias,
        default_autonomy: defaultAutonomy,
        quota_elasticity: quotaElasticity,
        quota_exhausted_behavior: exhaustedBehavior,
        handback_wrapup_owner: wrapupOwner,
        codex_wrapup_reserve_percent: wrapupReserve,
        mode: "manual",
        manual_model: m,
        manual_reasoning_effort: e,
      });
    } else {
      const primary = (document.getElementById("sb-auto-primary") as HTMLSelectElement | null)?.value || "gpt-6.2-sol";
      const review = (document.getElementById("sb-auto-review") as HTMLSelectElement | null)?.value ?? "";
      const plan = (document.getElementById("sb-stage-plan") as HTMLSelectElement | null)?.value || "medium";
      const execute = (document.getElementById("sb-stage-execute") as HTMLSelectElement | null)?.value || "high";
      const reviewEffort = (document.getElementById("sb-stage-review") as HTMLSelectElement | null)?.value || "medium";
      const blockHigh = (document.getElementById("sb-block-high-cost") as HTMLInputElement | null)?.checked ?? true;
      const note = (document.getElementById("sb-orch-note") as HTMLInputElement | null)?.value?.trim() || "";
      await savePrefs({
        session_key: sessionKey,
        codex_enabled: effectiveEnabled,
        default_profile: defaultProfile,
        execution_bias: executionBias,
        default_autonomy: defaultAutonomy,
        quota_elasticity: quotaElasticity,
        quota_exhausted_behavior: exhaustedBehavior,
        handback_wrapup_owner: wrapupOwner,
        codex_wrapup_reserve_percent: wrapupReserve,
        mode: "auto",
        auto_primary_model: primary,
        auto_review_model: review,
        auto_effort_by_stage: {
          plan,
          execute,
          review: reviewEffort,
        },
        block_high_cost_models: blockHigh,
        orchestration_note: note,
      });
    }
    return;
  }
  if (button.id === "sb-copy-thread" && currentThreadId) {
    await copyWithFeedback(currentThreadId, "Thread ID");
    flashCopyButton(button);
    return;
  }
  if (button.dataset.file) {
    await openFileInAuxPane(app, currentCwd, button.dataset.file);
    return;
  }
  if (button.id === "sb-sync-session") {
    const caps = app.getHostCapabilities();
    if (!caps?.message) {
      showToast(t("sbSyncUnavailableToast"));
      return;
    }
    button.disabled = true;
    try {
      const res = await app.sendMessage({
        role: "user",
        content: [{ type: "text", text: t("sbSyncChatPrompt") }],
      });
      if (res?.isError) {
        showToast(t("sbSyncUnavailableToast"));
        button.disabled = false;
      } else {
        showToast(t("sbSyncSentToast"));
      }
    } catch {
      showToast(t("sbSyncUnavailableToast"));
      button.disabled = false;
    }
    return;
  }
  if (button.dataset.nextTip) {
    runningTipIndex = (runningTipIndex + 1) % RUNNING_TIP_KEYS.length;
    renderStatusBanner(true);
    return;
  }
  if (button.dataset.dismissRecord) {
    dismissedRecordId = button.dataset.dismissRecord;
    saveSessionStorageKey("codex_mcp_dismissed_record_id", dismissedRecordId);
    renderState(true);
    return;
  }
  if (button.dataset.cycleLive) {
    const activeOrdered = (snapshot?.active_calls || []).slice().sort((a, b) => a.call_id.localeCompare(b.call_id));
    if (activeOrdered.length > 1) {
      const idx = activeOrdered.findIndex((c) => c.call_id === stickyLiveCallId);
      const next = activeOrdered[(idx + 1) % activeOrdered.length];
      stickyLiveCallId = next.call_id;
      renderState(true);
    }
    return;
  }
  if (button.dataset.cancel) {
    const cancelJobId = button.dataset.cancel;
    if (
      telemetryViewMode !== "session" ||
      !currentSessionKey ||
      !displayedRecord ||
      displayedRecord.job_id !== cancelJobId ||
      displayedRecord.session_key !== currentSessionKey
    ) {
      return;
    }
    button.disabled = true;
    button.textContent = t("cancelling");
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_CANCEL_TASK, arguments: { job_id: cancelJobId } });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const payload = extractStructuredPayload<{ status?: string; cancel_requested?: boolean }>(res);
        if (payload?.status === "cancelled" || payload?.cancel_requested === true) {
          showToast(t("cancelledToast"));
        }
      }
      await fetchTelemetry();
    } catch (caught) {
      showToast(extractToolError(null, caught) || t("refreshFailed"), true);
    } finally {
      if (button.isConnected) {
        button.disabled = false;
        button.textContent = t("cancel");
      }
    }
  }
}, { signal: lifecycleAbort.signal });

onLangChange(() => {
  mountShell();
  if (prefsLoaded) {
    void syncConversationContext(prefsData);
  }
});

lifecycleTimers.push(
  window.setInterval(() => {
    if (document.hidden || liveStartMono === null || !liveCallId) return;
    const titleEl = document.getElementById("sb-title");
    if (!titleEl) return;
    const elapsed = formatDuration(performance.now() - liveStartMono);
    titleEl.textContent = phaseTitle(livePhase, elapsed);
  }, 250),
  window.setInterval(() => {
    if (document.hidden || !liveCallId) return;
    runningTipIndex = (runningTipIndex + 1) % RUNNING_TIP_KEYS.length;
    renderStatusBanner(true);
  }, 6000),
  window.setInterval(() => {
    if (!document.hidden && shouldAutoRefreshQuota(quotaData)) {
      void fetchQuota(isQuotaResetPassed(quotaData));
    }
  }, 30000),
  window.setInterval(() => {
    if (!document.hidden && prefsData.tibo_monitor_enabled !== false) {
      void fetchTiboStatus(false);
    }
  }, 30 * 60 * 1000),
  window.setInterval(() => {
    if (!document.hidden && !isEditingDrawer() && !hasActiveDrawerUnsavedChanges()) {
      void fetchPrefs(false);
    }
  }, 15000),
);

window.addEventListener("focus", () => {
  if (!document.hidden) {
    if ((hasAppliedDefaultView || prefsLoaded) && telemetryViewMode === "all" && !snapshot) {
      void fetchTelemetry(false);
    }
    if (shouldAutoRefreshQuota(quotaData)) {
      void fetchQuota(isQuotaResetPassed(quotaData));
    }
    if (!isEditingDrawer() && !hasActiveDrawerUnsavedChanges()) void fetchPrefs(false);
  }
}, { signal: lifecycleAbort.signal });

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    if (hasAppliedDefaultView || prefsLoaded) {
      void fetchTelemetry(false);
      refreshQuotaDecisionsScoped(true);
      quotaDecisionsCtrl.syncPolling();
    }
    void agyCtrl.fetchOverview(true);
    agyCtrl.syncPolling();
    if (shouldAutoRefreshQuota(quotaData)) {
      void fetchQuota(isQuotaResetPassed(quotaData));
    }
    if (prefsData.tibo_monitor_enabled !== false) void fetchTiboStatus(false);
    if (!isEditingDrawer() && !hasActiveDrawerUnsavedChanges()) void fetchPrefs(false);
  } else {
    agyCtrl.stopPolling();
    quotaDecisionsCtrl.stopPolling();
    if (telemetryPollTimer !== null) {
      window.clearTimeout(telemetryPollTimer);
      telemetryPollTimer = null;
    }
  }
}, { signal: lifecycleAbort.signal });
lifecycleAbort.signal.addEventListener("abort", () => {
  if (telemetryPollTimer !== null) {
    window.clearTimeout(telemetryPollTimer);
    telemetryPollTimer = null;
  }
});

async function adoptTempOverrideOntoPermanent(tempKey: string, permanentKey: string): Promise<void> {
  const seq = ++prefsReqSeq;
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_ADOPT_SESSION,
      arguments: { session_key: permanentKey, adopt_session_key: tempKey },
    });
    if (seq !== prefsReqSeq) return;
    const data = extractStructuredPayload<UserPrefsPayload>(res);
    if (data && !res?.isError) {
      if (activeDrawer) {
        syncDraftFromDom();
      }
      const normalized = normalizePrefs(data);
      const keepOpenDraft = hasActiveDrawerUnsavedChanges();
      prefsData = normalized;
      if (!keepOpenDraft) {
        draftPrefs = structuredClone(normalized);
      }
      currentSessionKey = permanentKey;
      hostBoundSessionKey = permanentKey;
      sessionBindingMode = "explicit";
      onSidebarSessionIdentityChanged();
      // Self-heal adoption happened after an explicit tool call saw no override yet:
      // only notify the model once if the adopted override actually enabled Codex.
      pendingConfigSync = normalized.codex_enabled
        ? {
            sessionKey: permanentKey,
            baseline: {
              codex_enabled: false,
              default_profile: "auto",
              execution_bias: "capability_native",
              default_autonomy: "checkpoint",
              quota_elasticity_key: "on:balanced",
              orchestration_note: "",
            },
          }
        : null;
      refreshQuotaDecisionsScoped(true);
      await syncConversationContext(prefsData);
      renderHeaderPills();
      renderDrawer();
      renderState(true);
      showToast(t("sbSessionAdoptedToast"));
    }
  } catch {
    // Fall back to keeping local state visible until next save.
  }
}

app.ontoolinput = (params) => {
  const args = params?.arguments as Record<string, unknown> | undefined;
  const rawKey = typeof args?.session_key === "string" ? args.session_key.trim() : "";
  if (rawKey && hostContextSessionKey && rawKey !== hostContextSessionKey) {
    return;
  }
  if (args?.enable_codex === true) {
    telemetryViewMode = "session";
    hasAppliedDefaultView = true;
  }
  if (rawKey && HOST_SESSION_KEY_RE.test(rawKey)) {
    const prevBound = hostBoundSessionKey;
    const prevLiveTempKey =
      !rawKey.startsWith("conv-") &&
      typeof args?.enable_codex !== "boolean" &&
      !args?.adopt_session_key &&
      currentSessionKey &&
      currentSessionKey.startsWith("conv-") &&
      Boolean(prefsData.has_session_override)
        ? currentSessionKey
        : null;
    const keyChanged = commitSessionKey(rawKey, "explicit", { isHostConfirmed: true });
    if (prevLiveTempKey) {
      pendingTempAdoptionByKey.set(rawKey, prevLiveTempKey);
      if (pendingTempAdoptionByKey.size > 16) {
        const oldestKey = pendingTempAdoptionByKey.keys().next().value;
        if (oldestKey) pendingTempAdoptionByKey.delete(oldestKey);
      }
    }
    if (typeof args?.enable_codex === "boolean" && !rawKey.startsWith("conv-")) {
      suppressTempReplayForKey = rawKey;
      pendingTempAdoptionByKey.delete(rawKey);
    }
    if (prevBound !== hostBoundSessionKey) {
      draftSessionKey = null;
    }
    const clearedPending =
      !rawKey.startsWith("conv-") &&
      (pendingConfigSync?.sessionKey === rawKey || args?.enable_codex === true);
    if (clearedPending) {
      pendingConfigSync = null;
    }
    if (keyChanged || args?.enable_codex === true) {
      bumpBindingGeneration(telemetryViewMode === "session");
      renderState(true);
      scheduleSidebarTelemetryPoll(true);
    }
    if (prefsLoaded && clearedPending) {
      void syncConversationContext(prefsData);
    }
    pendingToolInputGensByKey.set(rawKey, bindingGeneration);
    if (pendingToolInputGensByKey.size > 16) {
      const oldestKey = pendingToolInputGensByKey.keys().next().value;
      if (oldestKey) pendingToolInputGensByKey.delete(oldestKey);
    }
  } else {
    pendingAnonToolInputGen = bindingGeneration;
  }
};

app.ontoolresult = (result) => {
  const rawData = extractStructuredPayload<
    TelemetrySnapshot & {
      session_key?: string | null;
      codex_activated?: boolean;
      prefs?: Partial<UserPrefsPayload>;
      account_pool?: AccountPoolPayload | null;
    }
  >(result);
  if (!rawData) return;
  const data = normalizeTelemetrySnapshot(rawData);
  if (data.account_pool) {
    accountPoolReqSeq += 1;
    const activeChanged = applyCommittedCodexAccountChange(data.account_pool.active_account_id, data.account_pool);
    accountPoolError = null;
    syncLoginPollingFromPool(data.account_pool);
    syncCodexQuotaUnavailableBoundary();
    renderHeaderPills();
    if (activeDrawer === "accounts" || activeDrawer === "quota") renderDrawer();
    if (activeChanged && prefsData.codex_enabled) {
      void fetchQuota(true);
    }
  }

  const incomingKey =
    typeof data.session_key === "string" && data.session_key.trim()
      ? data.session_key.trim()
      : typeof data.resolved_session_key === "string" && data.resolved_session_key.trim()
        ? data.resolved_session_key.trim()
        : typeof data.prefs?.session_key === "string" && data.prefs.session_key.trim()
          ? data.prefs.session_key.trim()
          : null;
  const incomingBindingMode: "explicit" | "auto_restored" =
    data.binding_mode === "auto_restored" ? "auto_restored" : "explicit";
  let recordedGen: number | null = null;
  if (incomingKey && pendingToolInputGensByKey.has(incomingKey)) {
    recordedGen = pendingToolInputGensByKey.get(incomingKey) ?? null;
    pendingToolInputGensByKey.delete(incomingKey);
  } else if (pendingAnonToolInputGen !== null) {
    recordedGen = pendingAnonToolInputGen;
    pendingAnonToolInputGen = null;
  }

  // Reject stale tool results if the user switched sessions/views after that tool call began.
  if (recordedGen !== null && recordedGen !== bindingGeneration) {
    return;
  }
  if (hostContextSessionKey && incomingKey && incomingKey !== hostContextSessionKey) {
    return;
  }
  const resultAct = normalizeSidebarActivation(data.last_activation);
  if (recordedGen === null && resultAct && resultAct.seq <= lastSeenActivationSeq) {
    return;
  }
  if (
    recordedGen === null &&
    incomingKey &&
    hostBoundSessionKey &&
    !hostBoundSessionKey.startsWith("conv-") &&
    incomingKey !== hostBoundSessionKey
  ) {
    const isFreshLiveActivation = Boolean(
      data.codex_activated &&
        !hostContextSessionKey &&
        resultAct &&
        resultAct.session_key === incomingKey &&
        resultAct.seq > lastSeenActivationSeq,
    );
    if (!isFreshLiveActivation) {
      return;
    }
  }
  if (incomingKey && resultAct && resultAct.session_key === incomingKey) {
    if (resultAct.seq > lastSeenActivationSeq) {
      lastSeenActivationSeq = resultAct.seq;
    }
    activationSyncInitialized = true;
  } else if (!incomingKey && resultAct) {
    if (reconcileSidebarActivation(resultAct)) {
      return;
    }
  }

  syncSessionMetadataFromSnapshot(data);

  // Ignore late unbound `{}` or temporary `conv-*` tool results once this pane is already bound.
  if (
    (!incomingKey && currentSessionKey) ||
    isPermanentKeyProtected(incomingKey) ||
    (incomingBindingMode === "auto_restored" &&
      currentSessionKey &&
      !currentSessionKey.startsWith("conv-") &&
      sessionBindingMode === "explicit" &&
      incomingKey !== currentSessionKey)
  ) {
    return;
  }

  const incomingDefaultView: TelemetryViewMode | null =
    data.prefs?.sidebar_default_view === "session"
      ? "session"
      : data.prefs?.sidebar_default_view === "all"
        ? "all"
        : null;
  if (data.codex_activated) {
    telemetryViewMode = "session";
    hasAppliedDefaultView = true;
  } else if (incomingDefaultView && !hasAppliedDefaultView) {
    hasAppliedDefaultView = true;
    if (!hasUserToggledView && incomingDefaultView !== telemetryViewMode) {
      telemetryViewMode = incomingDefaultView;
      ++telemetryReqSeq;
      if (telemetryViewMode === "session" && !incomingKey && !currentSessionKey) {
        snapshot = null;
        displayedRecord = null;
        currentCwd = "";
        currentThreadId = "";
        liveCallId = null;
        liveStartMono = null;
      }
    }
  }

  const prevKey = currentSessionKey;
  const prevHadOverride = Boolean(prefsData.has_session_override);
  const stashedTempKey = incomingKey ? pendingTempAdoptionByKey.get(incomingKey) ?? null : null;
  if (incomingKey) {
    pendingTempAdoptionByKey.delete(incomingKey);
  }
  const candidateTempKey =
    prevKey && prevKey.startsWith("conv-") && prevHadOverride
      ? prevKey
      : stashedTempKey && stashedTempKey.startsWith("conv-")
        ? stashedTempKey
        : null;

  let shouldRepollAll = false;
  if (incomingKey) {
    // Always invalidate in-flight polling requests so stale polls cannot overwrite a fresher tool result.
    const effectiveDefaultView = incomingDefaultView ?? (hasAppliedDefaultView ? prefsData.sidebar_default_view : null);
    if (data.codex_activated) {
      telemetryViewMode = "session";
      hasAppliedDefaultView = true;
      if (!incomingKey.startsWith("conv-")) {
        suppressTempReplayForKey = incomingKey;
      }
    } else if (!hasUserToggledView && effectiveDefaultView === "session") {
      telemetryViewMode = "session";
    }
    const keyChanged = commitSessionKey(incomingKey, incomingBindingMode, {
      isHostConfirmed: incomingBindingMode === "explicit",
    });
    if (keyChanged) {
      bumpBindingGeneration(telemetryViewMode === "session");
    } else {
      ++telemetryReqSeq;
    }
    syncSessionMetadataFromSnapshot(data);
    if (telemetryViewMode === "session") {
      snapshot = data;
    } else if (data.binding_mode === "auto_restored" && data.prefs?.sidebar_default_view === "all") {
      snapshot = data;
    } else {
      shouldRepollAll = true;
    }
  } else if (telemetryViewMode === "all") {
    snapshot = data;
  }

  // Self-heal Bug 3: if an EXPLICIT permanent conversation key arrives with no override yet, while this sidebar
  // holds a pending temporary `conv-*` override (e.g. codex_enabled=false), adopt it atomically instead
  // of overwriting the UI with global defaults! Never adopt onto an auto-restored session.
  if (
    incomingBindingMode === "explicit" &&
    incomingKey &&
    !incomingKey.startsWith("conv-") &&
    !data.codex_activated &&
    incomingKey !== suppressTempReplayForKey &&
    candidateTempKey &&
    candidateTempKey !== incomingKey &&
    data.prefs &&
    data.prefs.has_session_override === false &&
    !inFlightSessionSave
  ) {
    void adoptTempOverrideOntoPermanent(candidateTempKey, incomingKey);
    renderState(true);
    if (shouldRepollAll) {
      void fetchTelemetry();
    } else if (telemetryViewMode === "all" || currentSessionKey) {
      scheduleSidebarTelemetryPoll();
    }
    return;
  }

  if ("session_key" in data || data.prefs) {
    const wasLoading = prefsLoading;
    const hasPendingUserSave = Boolean(inFlightSessionSave);
    ++prefsReqSeq;
    prefsLoading = false;
    prefsLoadFailed = false;
    if (data.prefs) {
      const sameDraftSession = draftSessionKey === (hostBoundSessionKey || null);
      if (activeDrawer && sameDraftSession) {
        syncDraftFromDom();
      }
      const hadUnsavedLocalEdits = prefsLoaded && sameDraftSession && hasActiveDrawerUnsavedChanges();
      prefsLoaded = true;
      prefsData = normalizePrefs(data.prefs);
      if (
        incomingBindingMode === "explicit" &&
        incomingKey &&
        !incomingKey.startsWith("conv-") &&
        (pendingConfigSync?.sessionKey === incomingKey || data.codex_activated)
      ) {
        pendingConfigSync = null;
      }
      if (!hasPendingUserSave && (!hadUnsavedLocalEdits || wasLoading || !sameDraftSession || currentSessionKey !== prevKey)) {
        draftPrefs = structuredClone(prefsData);
        draftSessionKey = hostBoundSessionKey || null;
      }
      renderHeaderPills();
      if (activeDrawer) renderDrawer();
      if (!hasPendingUserSave) {
        void syncConversationContext(prefsData);
      }
    } else if (incomingKey && !hasPendingUserSave) {
      void fetchPrefs(true);
    }
  }
  renderState(true);
  if (shouldRepollAll || (telemetryViewMode === "all" && (!snapshot || !(snapshot.history?.length || snapshot.active_calls?.length)))) {
    void fetchTelemetry();
  } else {
    scheduleSidebarTelemetryPoll();
  }
};

function applyHostConversationKey(ctx: unknown, deferFetch = false): void {
  const hostKey = extractHostConversationKey(ctx);
  if (!hostKey) return;
  hostContextSessionKey = hostKey;
  if (!commitSessionKey(hostKey, "explicit", { isHostConfirmed: true })) return;
  bumpBindingGeneration(telemetryViewMode === "session");
  if (deferFetch) return;
  void fetchPrefs(false);
  if (hasAppliedDefaultView || prefsLoaded) {
    void fetchTelemetry();
    refreshQuotaDecisionsScoped(true);
  }
  renderState(true);
}

app.onhostcontextchanged = (ctx) => {
  applyThemeFromContext(ctx);
  applyHostConversationKey(ctx, !hasAppliedDefaultView && !prefsLoaded);
  orb?.redraw();
};

mountShell();
if (!hotState) {
  await app.connect();
}
const initialHostCtx = hotState?.hostContext ?? app.getHostContext();
applyThemeFromContext(initialHostCtx);
applyHostConversationKey(initialHostCtx, true);
orb?.redraw();
renderState(true);
void agyCtrl.fetchOverview(true);
void fetchPrefs().then(() => {
  if ((hasAppliedDefaultView || prefsLoaded) && !snapshot) {
    void fetchTelemetry(true);
  }
  refreshQuotaDecisionsScoped(true);
  void fetchQuota(false);
  void fetchAccountPool();
  if (prefsData.tibo_monitor_enabled !== false) {
    void fetchTiboStatus(false);
  }
});
if (hotState?.reloaded) {
  showToast(t("sbReloadedToast"));
}
