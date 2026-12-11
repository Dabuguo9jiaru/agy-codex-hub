import "./zod-csp.js";
import { App } from "@modelcontextprotocol/ext-apps";
import { AGY_ACCOUNTS_CSS, AgyAccountsController } from "./agy-accounts.js";
import { onLangChange, t, toggleLang } from "./i18n.js";
import { ICONS, stepKindIcon } from "./icons.js";
import { ParticleOrb, resolveOrbPhase, type OrbState } from "./particle-orb.js";
import {
  applyThemeFromContext,
  copyWithFeedback,
  defaultConditionForMetric,
  escapeHtml,
  extractStructuredPayload,
  extractToolError,
  flashCopyButton,
  formatClockTime,
  formatDuration,
  formatQuotaWindowShort,
  formatQuotaWindowTitle,
  formatRelativeAge,
  formatTokens,
  FROSTED_BASE_CSS,
  isQuotaFailureRecovered,
  normalizeResetCreditPolicy,
  openExternalLink,
  openFileInAuxPane,
  projectBasename,
  renderAccountPoolPanel,
  renderAccountSummaryBar,
  renderFileChips,
  renderGithubButton,
  renderLangButton,
  renderResetScenarioBuilder,
  renderTiboInsightsCard,
  renderTiboSaysBadge,
  shortCwd,
  showToast,
  sortResetConditionsByPriority,
  sortResetScenariosByPriority,
  syncResetScenariosFromDom,
  triggerButtonSpin,
  type AccountPoolPayload,
  type ConsumeResetCreditPayload,
  type ModelListPayload,
  type QuotaPayload,
  type QuotaWindow,
  type ResetCreditMetric,
  type TelemetryRecord,
  type TelemetrySnapshot,
  type TiboMonitorPayload,
  type UserPrefsPayload,
} from "./shared.js";

const DEFAULT_EFFORTS = ["low", "medium", "high", "xhigh", "max", "ultra"];

const DEFAULT_PREFS: UserPrefsPayload = {
  codex_enabled: true,
  delegation_strategy: "balanced",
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
  display: flex; flex-direction: column; gap: 10px; padding: 12px 13px;
  width: 100%; max-width: 100%; box-sizing: border-box; overflow: hidden;
}
.sb-card > * { min-width: 0; }
.sb-head {
  flex: none;
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 8px 10px; padding-bottom: 9px; border-bottom: 1px solid var(--fg-border);
}
.sb-scroll-body {
  flex: 1 1 auto; min-height: 0;
  display: flex; flex-direction: column; gap: 10px;
  overflow-y: auto; overflow-x: hidden;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  padding-right: 2px;
}
.sb-scroll-body > * { flex-shrink: 0; min-width: 0; }
.sb-scroll-body::-webkit-scrollbar { width: 5px; }
.sb-scroll-body::-webkit-scrollbar-track { background: transparent; }
.sb-scroll-body::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--fg-muted) 28%, transparent);
  border-radius: 999px;
}
.sb-scroll-body::-webkit-scrollbar-thumb:hover {
  background: color-mix(in srgb, var(--fg-muted) 48%, transparent);
}
#sb-agy-alert-host:empty, #sb-tibo-alert-host:empty, #sb-quota-guard-host:empty, #sb-drawer-host:empty,
#sb-view-banner-host:empty, #sb-progress:empty, #sb-steps:empty, #sb-files:empty, #sb-err:empty {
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
.sb-tibo-alert {
  display: grid; gap: 7px; padding: 9px 10px; border-radius: 9px;
  border: 1px solid color-mix(in srgb, var(--fg-accent) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 9%, var(--fg-surface));
}
.sb-tibo-head {
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
}
.sb-tibo-tag {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-accent);
}
.sb-tibo-age { font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.sb-tibo-text {
  font-size: var(--fg-fs-sm); line-height: var(--fg-lh-base); color: var(--fg-text);
  overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
}
.sb-tibo-actions { display: flex; flex-wrap: wrap; gap: 5px; }
.sb-tibo-actions .btn { height: 24px; padding: 0 8px; font-size: var(--fg-fs-xs); }
.sb-head-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.sb-head-right {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  margin-left: auto; min-width: 0;
}
.sb-head-divider { width: 1px; height: 14px; background: var(--fg-border); flex: none; }
.sb-head .controls { flex: none; display: inline-flex; align-items: center; gap: 5px; }
.sb-head .btn {
  height: 25px; padding: 0 9px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1;
}
.sb-head-title { font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); color: var(--fg-text); letter-spacing: -0.01em; }
.sb-meta-groups { display: grid; gap: 7px; }
.sb-accounts-group {
  display: grid; gap: 6px; padding: 7px; border-radius: 11px;
  border: 1px solid var(--fg-border);
  background: color-mix(in srgb, var(--fg-surface-2) 48%, var(--fg-surface));
}
.sb-accounts-group-head {
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
  padding: 0 3px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-subtle);
  letter-spacing: 0.01em;
}
.sb-group-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  width: 100%; text-align: left;
  padding: 7px 10px; min-height: 38px; border-radius: 9px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); cursor: pointer;
  transition: border-color 140ms ease, background 140ms ease;
}
.sb-accounts-group .sb-group-bar {
  background: var(--fg-surface);
}
.sb-group-bar:hover { border-color: var(--fg-border-strong); }
.sb-group-bar.is-open {
  border-color: color-mix(in srgb, var(--fg-accent) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 7%, var(--fg-surface-2));
}
.sb-group-bar.is-alert-warn {
  border-color: color-mix(in srgb, var(--fg-warn) 58%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 6%, var(--fg-surface));
}
.sb-group-bar.is-alert-err {
  border-color: color-mix(in srgb, var(--fg-err) 60%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 6%, var(--fg-surface));
}
.sb-group-main {
  display: flex; align-items: center; flex-wrap: wrap; gap: 5px 6px;
  flex: 1; min-width: 0;
}
.sb-group-label {
  display: inline-flex; align-items: center; justify-content: flex-start;
  min-width: 56px; font-size: var(--fg-fs-base); font-weight: var(--fg-w-bold); color: var(--fg-text);
  letter-spacing: 0.01em; flex: none; white-space: nowrap;
}
.sb-group-action {
  display: inline-flex; align-items: center; gap: 3px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); color: var(--fg-muted); flex: none;
  padding: 2px 9px; border-radius: 999px; background: var(--fg-surface);
  border: 1px solid var(--fg-border); white-space: nowrap;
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
.sb-view-banner.is-session-bound {
  background: color-mix(in srgb, var(--fg-ok) 8%, var(--fg-surface-2));
  border-color: color-mix(in srgb, var(--fg-ok) 28%, var(--fg-border));
  color: var(--fg-ok);
}
.sb-view-banner.is-session-unbound {
  background: color-mix(in srgb, var(--fg-warn) 9%, var(--fg-surface-2));
  border-color: color-mix(in srgb, var(--fg-warn) 32%, var(--fg-border));
  color: var(--fg-warn);
}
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
  padding: 2px 9px; border-radius: 999px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); line-height: 1.4;
  background: var(--fg-surface); border: 1px solid var(--fg-border); color: var(--fg-text);
  max-width: 100%; overflow-wrap: anywhere;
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

.sb-drawer {
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px;
  padding: 11px 12px; border-radius: 10px;
  border: 1px solid var(--fg-border-strong);
  background: color-mix(in srgb, var(--fg-surface-2) 65%, var(--fg-surface));
}
.sb-drawer-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.sb-drawer-title { font-size: var(--fg-fs-base); font-weight: var(--fg-w-semibold); color: var(--fg-text); display: inline-flex; align-items: center; gap: 6px; }
.sb-drawer-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }

.sb-q-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
.sb-q-box {
  display: grid; gap: 5px; padding: 8px 9px; border-radius: 8px;
  background: var(--fg-surface); border: 1px solid var(--fg-border); min-width: 0;
}
.sb-q-top { display: flex; justify-content: space-between; align-items: baseline; gap: 6px; font-size: var(--fg-fs-sm); }
.sb-q-name { color: var(--fg-muted); font-weight: var(--fg-w-medium); }
.sb-q-rem { color: var(--fg-text); font-weight: var(--fg-w-semibold); }
.sb-q-bar { height: 5px; border-radius: 999px; overflow: hidden; background: var(--fg-surface-2); }
.sb-q-fill { height: 100%; border-radius: inherit; transition: width 260ms ease; }
.sb-q-fill.q-ok { background: var(--fg-ok); }
.sb-q-fill.q-warn { background: var(--fg-warn); }
.sb-q-fill.q-err { background: var(--fg-err); }
.sb-q-foot { display: flex; justify-content: space-between; gap: 6px; font-size: var(--fg-fs-xs); color: var(--fg-subtle); flex-wrap: wrap; }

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
  font-size: var(--fg-fs-base); line-height: var(--fg-lh-base); color: var(--fg-muted);
  white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
}

.dot-progress { display: flex; align-items: center; gap: 8px; padding: 2px 0; min-width: 0; }
.dot-pill {
  height: 6px; border-radius: 999px; background: var(--fg-text); opacity: 0.78;
  transition: width 280ms cubic-bezier(.22,1,.36,1), background 200ms ease;
}
.dot-pill.is-done { background: var(--fg-ok); opacity: 0.86; }
.dot-pill.is-failed { background: var(--fg-err); opacity: 0.86; }
.dot-ticks { display: flex; flex: 1; justify-content: space-between; align-items: center; gap: 4px; }
.dot-tick { width: 3.5px; height: 3.5px; border-radius: 50%; background: var(--fg-border-strong); }
.dot-progress-num {
  flex: none; font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-muted); white-space: nowrap;
}
.sb-exec-panel {
  flex: 1 1 auto; display: flex; flex-direction: column; gap: 9px;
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

.step-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px; }
.step-item {
  display: flex; align-items: flex-start; gap: 8px; min-width: 0;
  padding: 6px 8px; border-radius: 8px;
  font-size: var(--fg-fs-base); line-height: 1.5; color: var(--fg-muted);
  transition: background 160ms ease, color 160ms ease;
}
.step-item.is-active { background: var(--fg-surface-2); color: var(--fg-text); font-weight: var(--fg-w-medium); }
.step-icon { width: 15px; height: 15px; flex: none; display: grid; place-items: center; margin-top: 2px; }
.step-icon.is-pulse { animation: sb-pulse 1.5s ease-in-out infinite; }
@keyframes sb-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.42; } }
.step-label {
  flex: 1; min-width: 0;
  white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
}
.step-time { flex: none; white-space: nowrap; font-size: var(--fg-fs-xs); margin-top: 2px; }

.sb-files { display: grid; gap: 6px; padding-top: 2px; }
.sb-files-title { font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-subtle); }
.sb-err {
  padding: 8px 10px; border-radius: var(--fg-radius-sm);
  background: color-mix(in srgb, var(--fg-err) 10%, transparent);
  color: var(--fg-err); font-size: var(--fg-fs-sm); line-height: var(--fg-lh-base); overflow-wrap: anywhere;
}
.sb-foot {
  margin-top: auto;
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 4px 8px;
  padding-top: 9px; border-top: 1px solid var(--fg-border);
  font-size: var(--fg-fs-xs); color: var(--fg-subtle); min-width: 0;
}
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
const app = hotState?.app ?? new App({ name: "AGY-Codex Status", version: "2.5.0" }, {}, { autoResize: false });
const agyCtrl = new AgyAccountsController({
  app,
  surface: "sidebar",
  isVisible: () => activeDrawer === "agy",
  onStateChange: () => {
    renderAgyTopBar();
    renderAgyCollapsedAlertBanner();
  },
  isCodexEnabled: () => prefsLoaded && !prefsLoadFailed && prefsData.codex_enabled !== false,
  onOffloadCodexFirst: async () => {
    if (!prefsLoaded || prefsLoadFailed || prefsData.codex_enabled === false) return;
    const sessionKey = currentSessionKey || generateSessionKey();
    await savePrefs(
      {
        session_key: sessionKey,
        delegation_strategy: "codex_first",
      },
      { strategyOnly: true, toastOnSuccess: t("agyOffloadSwitchedToast") },
    );
  },
});
const lifecycleTimers: number[] = [];
const lifecycleAbort = new AbortController();

function cleanupSidebarLifecycle(): void {
  agyCtrl.dispose();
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
let accountPoolData: AccountPoolPayload | null = null;
let accountPoolError: string | null = null;
let accountPoolLoading = false;
let accountBusy = false;
let loginPollTimer: number | null = null;
let lastNotifiedLoginTs: number | null = null;
let tiboData: TiboMonitorPayload | null = null;
let tiboChecking = false;
let prefsData: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let draftPrefs: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let modelList: ModelListPayload["models"] = [];
let lastRedeemError: string | null = null;
let selectedCreditId = "";
let lastQuotaGuardKey = "";
const REDEEM_KEY_STORAGE = "codex_mcp_pending_redeem_key";
const SIDEBAR_SESSION_STORAGE = "codex_mcp_sidebar_session_key";
const SIDEBAR_TEMP_OVERRIDE_STORAGE = "codex_mcp_sidebar_temp_override_key";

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

function loadPendingRedeemKey(): string | null {
  try {
    const val = window.localStorage.getItem(REDEEM_KEY_STORAGE);
    return val && val.trim() ? val.trim() : null;
  } catch {
    return null;
  }
}

function savePendingRedeemKey(key: string | null): void {
  pendingRedeemKey = key;
  try {
    if (key) window.localStorage.setItem(REDEEM_KEY_STORAGE, key);
    else window.localStorage.removeItem(REDEEM_KEY_STORAGE);
  } catch {
    // Ignore storage errors in sandboxed frames.
  }
}

let activeDrawer: "accounts" | "agy" | "quota" | "model" | null = hotState?.activeDrawer ?? null;
let confirmResetOpen = false;
let confirmRedeemAccountId: string | null = null;
let redeemingCredit = false;
let pendingRedeemKey: string | null = loadPendingRedeemKey();
let orb: ParticleOrb | null = null;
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
let telemetryViewMode: TelemetryViewMode = hotState?.telemetryViewMode ?? "all";
let hasUserToggledView = Boolean(hotState?.hasUserToggledView);
let hasAppliedDefaultView = Boolean(hotState?.hasUserToggledView);
let runningTipIndex = Math.floor(Math.random() * 9);
let lastBannerSig = "";
let displayedRecord: TelemetryRecord | null = null;
let dismissedRecordId: string | null = loadSessionStorageKey("codex_mcp_dismissed_record_id");
let currentSessionKey: string | null = hotState?.sessionKey ?? loadSessionStorageKey(SIDEBAR_SESSION_STORAGE);

function generateSessionKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `conv-${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`;
  }
  return `conv-${Date.now().toString(36)}-${Math.random().toString(16).slice(2, 8)}`;
}

function buildModelContextText(key: string, p: UserPrefsPayload): string {
  const maxFiles = p.routing_policy?.track_s?.max_files ?? 2;
  const maxLines = p.routing_policy?.track_s?.max_changed_lines ?? 80;
  const policyVer = p.routing_policy?.policy_version || "v1";
  const trackClause = `track_policy=${policyVer}(simple->antigravity<=${maxFiles}f/${maxLines}L; complex->dual_plan)`;
  if (!p.has_session_override) {
    return [
      `[Codex Session Config | session_key=${key}]`,
      `prefs_scope=global | ${trackClause}`,
      `This conversation follows AGY-Codex Hub global defaults. Read effective settings via codex_list_models(session_key="${key}"). Always pass session_key="${key}" to codex_list_models, codex_ask, codex_run_task, codex_start_task, codex_review, codex_generate_image, and codex_open_status in this conversation.`,
    ].join("\n");
  }
  if (!p.codex_enabled) {
    return [
      `[Codex Session Config | session_key=${key}]`,
      `codex_enabled=false | ${trackClause}`,
      `This conversation has disabled Codex. Do NOT call any Codex execution tools; complete all tasks locally on Antigravity. If you call codex_list_models or codex_open_status, pass session_key="${key}".`,
    ].join("\n");
  }
  const guard = quotaData?.quota_guard;
  const exhaustedBehavior = p.quota_exhausted_behavior === "ask_user" ? "ask_user" : "auto_handback";
  const hasKnownReset = Boolean(guard && !guard.reset_estimated && (guard.resets_at_iso || guard.resets_at));
  const resetText = hasKnownReset ? String(guard?.resets_at_iso || guard?.resets_at) : "unknown";
  const guardLine =
    guard?.paused
      ? guard.can_rotate
        ? `\nquota_guard=waiting_rotation(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; next=${guard.next_available_account || "standby"}) | Healthy Codex standby is available; wait for in-flight turn drain and automatic account rotation instead of duplicating queued Codex tasks locally.`
        : exhaustedBehavior === "ask_user"
          ? hasKnownReset
            ? `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=${resetText}; policy=ask_user) | No eligible Codex standby remains. Ask the user via ask_question whether to hand back locally or wait and auto-resume via schedule once resets_at passes.`
            : `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=unknown; policy=ask_user) | No eligible Codex standby remains and reset time is unknown. Do NOT call schedule; ask the user via ask_question whether to hand back locally or pause manually.`
          : `\nquota_guard=paused(5h_remaining=${guard.primary_remaining_percent ?? "?"}%<=${guard.threshold_percent}%; resets_at=${resetText}; policy=auto_handback) | Do NOT call Codex execution tools until 5h quota resets; complete tasks locally on Antigravity. Re-check via codex_list_models after resets_at to resume.`
      : "";
  const strat = p.delegation_strategy === "codex_first" ? "codex_first" : "balanced";
  const modelSummary =
    p.mode === "manual"
      ? `mode=manual | model=${p.manual_model || "gpt-6.2-sol"} | effort=${p.manual_reasoning_effort || "medium"}`
      : `mode=auto | primary=${p.auto_primary_model} | review=${p.auto_review_model || "same"} | stages(plan=${p.auto_effort_by_stage.plan}, execute=${p.auto_effort_by_stage.execute}, review=${p.auto_effort_by_stage.review})`;
  const noteLine = p.orchestration_note ? `\nnote=${p.orchestration_note}` : "";
  return [
    `[Codex Session Config | session_key=${key}]`,
    `codex_enabled=true | strategy=${strat} | exhausted_behavior=${exhaustedBehavior} | ${trackClause} | ${modelSummary}${guardLine}${noteLine}`,
    `Always pass session_key="${key}" to codex_list_models, codex_ask, codex_run_task, codex_start_task, codex_review, codex_generate_image, and codex_open_status in this conversation.`,
  ].join("\n");
}

async function syncConversationContext(p: UserPrefsPayload): Promise<boolean> {
  try {
    const caps = app.getHostCapabilities();
    if (!caps?.updateModelContext) return false;
    const key = p.session_key || currentSessionKey;
    if (key) {
      await app.updateModelContext({
        content: [{ type: "text", text: buildModelContextText(key, p) }],
      });
    } else {
      await app.updateModelContext({ content: [] });
    }
    return true;
  } catch {
    return false;
  }
}

function normalizePrefs(raw: Partial<UserPrefsPayload> | null | undefined): UserPrefsPayload {
  const src = raw || {};
  const stg = src.auto_effort_by_stage;
  return {
    codex_enabled: src.codex_enabled !== false,
    delegation_strategy: src.delegation_strategy === "codex_first" ? "codex_first" : "balanced",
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
    quota_exhausted_behavior: src.quota_exhausted_behavior === "ask_user" ? "ask_user" : "auto_handback",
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
      return "var(--fg-info)";
    case "executing":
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
  if ((draftPrefs.codex_enabled !== false) !== (prefsData.codex_enabled !== false)) return true;
  if (draftPrefs.codex_enabled === false) return false;
  if (
    draftPrefs.delegation_strategy !== prefsData.delegation_strategy ||
    (draftPrefs.quota_exhausted_behavior || "auto_handback") !==
      (prefsData.quota_exhausted_behavior || "auto_handback") ||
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
    Number(draftPrefs.quota_guard_5h_min_remaining_percent ?? 5) !==
      Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5) ||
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
  const isEnabled = prefsData.codex_enabled !== false;
  const switchChip = isEnabled
    ? `<span class="sb-chip is-on"><span class="sb-chip-dot"></span>${escapeHtml(t("sbStatusSwitchOn"))}</span>`
    : `<span class="sb-chip is-off"><span class="sb-chip-dot"></span>${escapeHtml(t("sbStatusSwitchOff"))}</span>`;
  const customScopeChip = isCustom
    ? `<span class="sb-chip is-custom">${escapeHtml(t("sbSessionScopeCustom"))}</span>`
    : "";

  let detailChips = "";
  if (isEnabled) {
    const stratLabel =
      prefsData.delegation_strategy === "codex_first" ? t("sbDelegationCodexFirst") : t("sbDelegationBalanced");
    const modeLabel = prefsData.mode === "manual" ? t("sbModeManual") : t("sbModeAuto");
    const askChip =
      prefsData.quota_exhausted_behavior === "ask_user"
        ? `<span class="sb-chip">${escapeHtml(t("sbExhaustedAskChip"))}</span>`
        : "";
    detailChips = `
      <span class="sb-chip">${escapeHtml(stratLabel)}</span>
      <span class="sb-chip">${escapeHtml(modeLabel)}</span>
      ${askChip}`;
  }
  const dirtyChip =
    activeDrawer === "model" && hasUnsavedModelChanges()
      ? `<span class="sb-chip is-dirty">${escapeHtml(t("sbUnsavedBadge"))}</span>`
      : "";

  const actionLabel = activeDrawer === "model" ? t("sbGroupActionClose") : t("sbGroupActionManage");
  host.innerHTML = `<button type="button" class="sb-group-bar ${activeDrawer === "model" ? "is-open" : ""}" data-drawer="model" title="${escapeHtml(t("sbModelDrawerTitle"))}">
    <span class="sb-group-main">
      <span class="sb-group-label">${escapeHtml(t("sbStatusPrefix"))}</span>
      ${switchChip}
      ${customScopeChip}
      ${detailChips}
      ${dirtyChip}
    </span>
    <span class="sb-group-action">${escapeHtml(actionLabel)}</span>
  </button>`;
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
  if (matchedLiveQ) {
    const credits = matchedLiveQ.reset_credits_available ?? 0;
    extraParts.push(
      `<span class="sb-chip" title="${escapeHtml(t("sbQuotaDrawerTitle"))}">${escapeHtml(t("sbPillCredits", { n: credits }))}</span>`,
    );
  }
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
  host.innerHTML = renderAccountSummaryBar({
    drawerId: "accounts",
    isOpen: codexDrawerOpen,
    title: `${t("sbAccountDrawerTitle")} · ${t("sbQuotaDrawerTitle")}`,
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
  });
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
  host.innerHTML = renderAccountSummaryBar({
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
  });
}

function renderAgyCollapsedAlertBanner(): void {
  const host = document.getElementById("sb-agy-alert-host");
  if (!host) return;
  if (activeDrawer === "agy") {
    host.innerHTML = "";
    return;
  }
  const alert = agyCtrl.getCollapsedAlert();
  if (!alert) {
    host.innerHTML = "";
    return;
  }
  const isErr = alert.severity === "err";
  const title = isErr ? t("agyCollapsedExhaustedTitle") : t("agyCollapsedLowTitle");
  const metrics = t("agyCollapsedMetrics", {
    h5: alert.h5 === null ? "—" : `${alert.h5}%`,
    w7: alert.w7 === null ? "—" : `${alert.w7}%`,
  });
  const showOffload = alert.canOffload && prefsData.delegation_strategy !== "codex_first";
  host.innerHTML = `<div class="sb-agy-alert ${isErr ? "is-err" : ""}" role="status">
    <div class="sb-agy-alert-head">
      <span class="sb-agy-alert-title">${ICONS.bolt}<span>${escapeHtml(title)}</span></span>
      <span class="sb-agy-alert-meta mono tabular">${escapeHtml(metrics)}</span>
    </div>
    <div class="sb-agy-alert-actions">
      ${showOffload ? `<button type="button" class="btn btn-primary" id="sb-agy-alert-offload" ${alert.offloading ? "disabled" : ""}>${ICONS.bolt}<span>${escapeHtml(t("agyOffloadShortBtn"))}</span></button>` : ""}
      <button type="button" class="btn btn-subtle" id="sb-agy-alert-open">${escapeHtml(t("agyCollapsedOpenBtn"))}</button>
    </div>
  </div>`;
}

function renderHeaderPills(): void {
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
    host.innerHTML = "";
    return;
  }
  if (g.paused) {
    const resetLabel = formatResetTime(g.resets_at, true) || g.resets_at_iso || "—";
    const text = g.can_rotate && g.next_available_account
      ? t("sbQuotaGuardRotateReady", { pct: g.threshold_percent ?? 5, next: g.next_available_account })
      : t("sbQuotaGuardPausedBanner", {
          rem: g.primary_remaining_percent ?? 0,
          pct: g.threshold_percent ?? 5,
          reset: resetLabel,
        });
    host.innerHTML = `<div class="guard-banner is-paused" role="status">
      <span class="sb-chip-dot" style="margin-top:5px;color:var(--fg-err);"></span>
      <span>${escapeHtml(text)}</span>
    </div>`;
    return;
  }
  host.innerHTML = "";
}

function renderTiboAlertBanner(): void {
  const host = document.getElementById("sb-tibo-alert-host");
  if (!host) return;
  if (!tiboData?.enabled || !tiboData.has_alert || !tiboData.latest_reset_post) {
    host.innerHTML = "";
    return;
  }
  const post = tiboData.latest_reset_post;
  const age = formatRelativeAge(post.published_at);
  host.innerHTML = `<div class="sb-tibo-alert" role="status">
    <div class="sb-tibo-head">
      <span class="sb-tibo-tag">${ICONS.bell}<span>${escapeHtml(t("tiboAlertTag"))}</span></span>
      ${age ? `<span class="sb-tibo-age mono tabular">${escapeHtml(age)}</span>` : ""}
    </div>
    <div class="sb-tibo-text">${escapeHtml(post.text)}</div>
    <div class="sb-tibo-actions">
      <button type="button" class="btn btn-primary" data-open-url="${escapeHtml(post.url)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboOpenPost"))}</span></button>
      <button type="button" class="btn btn-subtle" id="sb-tibo-refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("tiboRefreshQuota"))}</span></button>
      <button type="button" class="btn btn-subtle" data-tibo-dismiss="${escapeHtml(post.id)}">${escapeHtml(t("tiboDismiss"))}</button>
    </div>
  </div>`;
}

function renderQuotaWindowBox(label: string, win: QuotaWindow, isShort: boolean): string {
  const tone = quotaTone(win.used_percent);
  return `<div class="sb-q-box">
    <div class="sb-q-top">
      <span class="sb-q-name">${escapeHtml(label)}</span>
      <span class="sb-q-rem mono tabular">${escapeHtml(t("quotaRemaining", { pct: win.remaining_percent }))}</span>
    </div>
    <div class="sb-q-bar"><div class="sb-q-fill ${tone.cls}" style="width:${win.used_percent}%"></div></div>
    <div class="sb-q-foot mono tabular">
      <span>${escapeHtml(t("quotaUsed", { pct: win.used_percent }))}</span>
      <span>${escapeHtml(formatResetTime(win.resets_at, isShort))}</span>
    </div>
  </div>`;
}

function renderDrawer(): void {
  const host = document.getElementById("sb-drawer-host");
  if (!host) return;
  if (activeDrawer !== "agy") {
    agyCtrl.mount(null);
  }
  if (!activeDrawer) {
    host.innerHTML = "";
    return;
  }

  if (activeDrawer === "agy") {
    host.innerHTML = `<div class="sb-drawer" id="sb-agy-drawer-host"></div>`;
    agyCtrl.mount(document.getElementById("sb-agy-drawer-host"));
    return;
  }

  const renderCodexSubTabs = (activeTab: "accounts" | "quota"): string => `
    <div class="sb-seg" role="tablist" aria-label="${escapeHtml(t("sbAccountGroupLabel"))}">
      <button type="button" class="sb-seg-btn ${activeTab === "accounts" ? "is-active" : ""}" role="tab" aria-selected="${activeTab === "accounts"}" data-codex-tab="accounts">${escapeHtml(t("sbAccountDrawerTitle"))}</button>
      <button type="button" class="sb-seg-btn ${activeTab === "quota" ? "is-active" : ""}" role="tab" aria-selected="${activeTab === "quota"}" data-codex-tab="quota">${escapeHtml(t("sbQuotaDrawerTitle"))}</button>
    </div>`;

  if (activeDrawer === "accounts") {
    host.innerHTML = `<div class="sb-drawer">
      ${renderCodexSubTabs("accounts")}
      ${renderAccountPoolPanel(accountPoolData, prefsData.account_rotation_enabled !== false, accountBusy, "sb", {
        activeQuota: quotaData,
        proactiveEarliestReset: Boolean(prefsData.account_proactive_earliest_reset),
        error: accountPoolError,
        loading: accountPoolLoading,
      })}
    </div>`;
    return;
  }

  if (activeDrawer === "quota") {
    const q = quotaData;
    const credits = q?.reset_credits_available ?? 0;
    const pol = draftPrefs.reset_credit_policy;
    let bodyHtml = "";

    if (q?.mode === "api_key") {
      bodyHtml = `<div class="sb-desc">${escapeHtml(t("quotaApiKey"))}</div>`;
    } else if (!q?.available) {
      bodyHtml = `<div class="sb-desc">${escapeHtml(t("quotaUnavailable"))}</div>`;
    } else {
      const boxes: string[] = [];
      if (q.primary) boxes.push(renderQuotaWindowBox(formatQuotaWindowTitle(q.primary.window_minutes, t("quota5h")), q.primary, true));
      if (q.secondary) boxes.push(renderQuotaWindowBox(formatQuotaWindowTitle(q.secondary.window_minutes, t("quotaWeekly")), q.secondary, false));
      const planBadge = q.plan_type ? `<span class="sb-badge">${escapeHtml(String(q.plan_type).toUpperCase())}</span>` : "";
      const availCards = (q.reset_credits || []).filter((c) => c.status === "available" || c.status === "unknown");
      const cardSelectHtml = availCards.length >= 2
        ? `<div class="sb-field">
            <label for="sb-credit-select">${escapeHtml(t("sbCreditSelectCard"))}</label>
            <select id="sb-credit-select" class="sb-select">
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
      const guardPct = Number(draftPrefs.quota_guard_5h_min_remaining_percent ?? 5);
      const tiboOn = draftPrefs.tibo_monitor_enabled !== false;
      const guardDirty = prefsLoaded && guardPct !== Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5);
      const creditDirty =
        prefsLoaded && JSON.stringify(pol) !== JSON.stringify(prefsData.reset_credit_policy);
      const tiboDirty = prefsLoaded && tiboOn !== (prefsData.tibo_monitor_enabled !== false);
      const quotaDirty = guardDirty || creditDirty || tiboDirty;
      const pendingTagHtml = `<span class="sb-pending-tag">${escapeHtml(t("orchPendingTag"))}</span>`;
      const tiboStatusLine = !tiboOn
        ? ""
        : tiboData?.checked_at
          ? `${t("tiboLastChecked", { time: formatRelativeAge(tiboData.checked_at) || "0s" })} · ${
              tiboData.ok
                ? tiboData.has_alert
                  ? t("tiboAlertTag")
                  : tiboData.scanned_recent_count
                    ? t("tiboScannedNoAlert", { n: tiboData.scanned_recent_count })
                    : t("tiboNoAlert")
                : t("tiboFetchFailed")
            }`
          : t("tiboNoAlert");
      bodyHtml = `
        <div class="sb-q-grid">${boxes.join("")}</div>
        <div class="sb-credit-row">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${planBadge}
            <span class="mono tabular" style="font-size:var(--fg-fs-sm);font-weight:var(--fg-w-semibold);">${escapeHtml(t("quotaCredits", { n: credits }))}</span>
            ${renderTiboSaysBadge(tiboData)}
          </div>
          <button type="button" class="btn btn-subtle" id="sb-open-redeem" ${(credits <= 0 && !pendingRedeemKey) || redeemingCredit ? "disabled" : ""}>
            <span>${escapeHtml(redeemingCredit ? t("sbUsingCredit") : t("sbUseResetCredit"))}</span>
          </button>
        </div>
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
        <div class="sb-setting-block ${guardDirty ? "is-dirty" : ""}">
          <div class="sb-setting-head">
            <div class="sb-drawer-title">${escapeHtml(t("sbQuotaGuardTitle"))}</div>
            ${guardDirty ? pendingTagHtml : ""}
          </div>
          <div class="sb-desc">${escapeHtml(t("sbQuotaGuardDesc", { pct: guardPct }))}</div>
          <div class="sb-field sb-field-inline">
            <label for="sb-guard-5h-pct">${escapeHtml(t("sbQuotaGuardThresholdLabel"))}</label>
            <input id="sb-guard-5h-pct" class="sb-input mono tabular" type="number" min="0" max="50" step="1" value="${guardPct}" />
          </div>
        </div>
        <div class="sb-setting-block ${creditDirty ? "is-dirty" : ""}">
          <div class="sb-setting-head">
            <div class="sb-drawer-title">${escapeHtml(t("sbAutoCreditTitle"))}</div>
            ${creditDirty ? pendingTagHtml : ""}
          </div>
          <label class="sb-check">
            <input type="checkbox" id="sb-auto-credit-chk" ${pol.allow_model_auto_use ? "checked" : ""} />
            <span>${escapeHtml(t("sbAutoCreditEnable"))}</span>
          </label>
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
        </div>
        <div class="sb-setting-block ${tiboDirty ? "is-dirty" : ""}">
          <div class="sb-setting-head">
            <div class="sb-drawer-title">${ICONS.bell}<span>${escapeHtml(t("tiboMonitorTitle"))}</span></div>
            ${tiboDirty ? pendingTagHtml : ""}
          </div>
          <label class="sb-check">
            <input type="checkbox" id="sb-tibo-enable-chk" ${tiboOn ? "checked" : ""} />
            <span>${escapeHtml(t("tiboMonitorEnable"))}</span>
          </label>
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
        </div>
        <div class="sb-form-foot" style="gap:6px;flex-wrap:wrap;">
          ${quotaDirty ? `<div class="sb-unsaved-hint">${escapeHtml(t("orchUnsavedSaveHint"))}</div>` : ""}
          ${quotaDirty ? `<button type="button" class="btn btn-subtle" id="sb-discard-credit-policy">${escapeHtml(t("orchDiscardBtn"))}</button>` : ""}
          <button type="button" class="btn btn-primary" id="sb-save-credit-policy" ${!prefsLoaded || prefsLoading || prefsLoadFailed ? "disabled" : ""}>${escapeHtml(t("sbSavePolicy"))}</button>
        </div>
      `;
    }

    host.innerHTML = `<div class="sb-drawer">
      ${renderCodexSubTabs("quota")}
      <div class="sb-drawer-head">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="sb-drawer-title">${ICONS.gauge}<span>${escapeHtml(t("sbQuotaDrawerTitle"))}</span></span>
          ${hasUnsavedQuotaChanges() ? `<span class="sb-pending-tag">${escapeHtml(t("orchUnsavedBadge"))}</span>` : ""}
        </div>
        <div class="sb-drawer-actions">
          <button type="button" class="btn btn-subtle" id="sb-refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("refresh"))}</span></button>
        </div>
      </div>
      ${bodyHtml}
    </div>`;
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
  const renderEffortOptions = (efforts: string[], selected: string): string =>
    efforts
      .map((e) => `<option value="${escapeHtml(e)}" ${e === selected ? "selected" : ""}>${escapeHtml(e)}</option>`)
      .join("");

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

  const isCodexFirst = draftPrefs.delegation_strategy === "codex_first";
  const isAskOnLimit = draftPrefs.quota_exhausted_behavior === "ask_user";
  const isEnabled = draftPrefs.codex_enabled !== false;
  const savedEnabled = prefsData.codex_enabled !== false;
  const savedCodexFirst = prefsData.delegation_strategy === "codex_first";
  const savedAskOnLimit = prefsData.quota_exhausted_behavior === "ask_user";
  const savedManual = prefsData.mode === "manual";
  const liveTag = (isLive: boolean, isSelected: boolean): string =>
    isLive && !isSelected ? `<span class="sb-seg-live">${escapeHtml(t("sbEffectiveTag"))}</span>` : "";
  const activeMark = (selected: boolean): string => (selected ? `<span aria-hidden="true">✓</span>` : "");
  const maxFiles = draftPrefs.routing_policy?.track_s?.max_files ?? 2;
  const maxLines = draftPrefs.routing_policy?.track_s?.max_changed_lines ?? 80;
  const isCustomSession = Boolean(prefsData.has_session_override);
  const scopeBadge = isCustomSession ? t("sbSessionScopeCustom") : t("sbSessionScopeGlobal");
  const scopeHint = isCustomSession ? t("sbSessionCustomHint") : t("sbSessionGlobalHint");

  const enabledDirty = prefsLoaded && isEnabled !== savedEnabled;
  const stratDirty = prefsLoaded && isCodexFirst !== savedCodexFirst;
  const exhaustedDirty = prefsLoaded && isAskOnLimit !== savedAskOnLimit;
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

  const strategyAndModelHtml = isEnabled
    ? `
      <div class="sb-setting-block ${stratDirty ? "is-dirty" : ""}">
        <div class="sb-setting-head">
          <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbDelegationTitle"))}</div>
          ${stratDirty ? pendingTagHtml : ""}
        </div>
        <div class="sb-seg">
          <button type="button" class="sb-seg-btn ${!isCodexFirst ? "is-active" : ""}" data-set-strategy="balanced">${activeMark(!isCodexFirst)}<span>${escapeHtml(t("sbDelegationBalanced"))}</span>${liveTag(savedEnabled && !savedCodexFirst, !isCodexFirst)}</button>
          <button type="button" class="sb-seg-btn ${isCodexFirst ? "is-active" : ""}" data-set-strategy="codex_first">${activeMark(isCodexFirst)}<span>${escapeHtml(t("sbDelegationCodexFirst"))}</span>${liveTag(savedEnabled && savedCodexFirst, isCodexFirst)}</button>
        </div>
        <div class="sb-desc">${escapeHtml(isCodexFirst ? t("sbDelegationCodexFirstDesc", { files: maxFiles, lines: maxLines }) : t("sbDelegationBalancedDesc", { files: maxFiles, lines: maxLines }))}</div>
      </div>
      <div class="sb-setting-block ${exhaustedDirty ? "is-dirty" : ""}">
        <div class="sb-setting-head">
          <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbExhaustedBehaviorTitle"))}</div>
          ${exhaustedDirty ? pendingTagHtml : ""}
        </div>
        <div class="sb-seg">
          <button type="button" class="sb-seg-btn ${!isAskOnLimit ? "is-active" : ""}" data-set-exhausted="auto_handback">${activeMark(!isAskOnLimit)}<span>${escapeHtml(t("sbExhaustedAutoHandback"))}</span>${liveTag(savedEnabled && !savedAskOnLimit, !isAskOnLimit)}</button>
          <button type="button" class="sb-seg-btn ${isAskOnLimit ? "is-active" : ""}" data-set-exhausted="ask_user">${activeMark(isAskOnLimit)}<span>${escapeHtml(t("sbExhaustedAskUser"))}</span>${liveTag(savedEnabled && savedAskOnLimit, isAskOnLimit)}</button>
        </div>
        <div class="sb-desc">${escapeHtml(isAskOnLimit ? t("sbExhaustedAskUserDesc") : t("sbExhaustedAutoHandbackDesc"))}</div>
      </div>
      <div class="sb-setting-block ${modelBlockDirty ? "is-dirty" : ""}">
        <div class="sb-setting-head">
          <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbModelControlTitle"))}</div>
          ${modelBlockDirty ? pendingTagHtml : ""}
        </div>
        <div class="sb-seg">
          <button type="button" class="sb-seg-btn ${!isManual ? "is-active" : ""}" data-set-mode="auto">${activeMark(!isManual)}<span>${escapeHtml(t("sbModeAuto"))}</span>${liveTag(savedEnabled && !savedManual, !isManual)}</button>
          <button type="button" class="sb-seg-btn ${isManual ? "is-active" : ""}" data-set-mode="manual">${activeMark(isManual)}<span>${escapeHtml(t("sbModeManual"))}</span>${liveTag(savedEnabled && savedManual, isManual)}</button>
        </div>
        ${modeFieldsHtml}
      </div>`
    : "";

  host.innerHTML = `<div class="sb-drawer">
    <div class="sb-drawer-head">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
        <span class="sb-drawer-title">${escapeHtml(t("sbModelDrawerTitle"))}</span>
        ${isCustomSession ? `<span class="sb-chip is-custom" style="font-size:var(--fg-fs-xs);padding:1px 7px;">${escapeHtml(t("sbSessionScopeCustom"))}</span>` : ""}
        ${modelDirty ? `<span class="sb-pending-tag">${escapeHtml(t("orchUnsavedBadge"))}</span>` : ""}
      </div>
    </div>
    <div class="sb-desc">${escapeHtml(scopeHint)}</div>
    <div class="sb-setting-block ${enabledDirty ? "is-dirty" : ""}">
      <div class="sb-setting-head">
        <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbCodexSwitchTitle"))}</div>
        ${enabledDirty ? pendingTagHtml : ""}
      </div>
      <div class="sb-seg">
        <button type="button" class="sb-seg-btn ${isEnabled ? "is-active" : ""}" data-set-enabled="true">${activeMark(isEnabled)}<span>${escapeHtml(t("sbCodexEnableBtn"))}</span>${liveTag(savedEnabled, isEnabled)}</button>
        <button type="button" class="sb-seg-btn ${!isEnabled ? "is-active is-warn-tone" : ""}" data-set-enabled="false">${activeMark(!isEnabled)}<span>${escapeHtml(t("sbCodexDisableBtn"))}</span>${liveTag(!savedEnabled, !isEnabled)}</button>
      </div>
      <div class="sb-desc" ${!isEnabled ? 'style="color:var(--fg-warn);"' : ""}>${escapeHtml(isEnabled ? t("sbCodexEnabledHint") : t("sbCodexDisabledDesc"))}</div>
    </div>
    ${strategyAndModelHtml}
    <div class="sb-form-foot" style="gap:6px;flex-wrap:wrap;">
      ${modelDirty ? `<div class="sb-unsaved-hint">${escapeHtml(t("sbUnsavedSaveHint"))}</div>` : ""}
      ${modelDirty ? `<button type="button" class="btn btn-subtle" id="sb-discard-model-prefs" ${Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("orchDiscardBtn"))}</button>` : ""}
      ${isCustomSession || contextClearPending ? `<button type="button" class="btn btn-subtle" id="sb-reset-session-prefs" ${Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("sbResetSessionPrefs"))}</button>` : ""}
      <button type="button" class="btn btn-primary" id="sb-save-model-prefs" ${Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("sbSaveSessionPolicy"))}</button>
    </div>
  </div>`;
  renderEffectiveStatusBar();
}

function mountShell(): void {
  orb?.destroy();
  orb = null;
  lastRenderSig = "";
  lastBannerSig = "";
  root.innerHTML = `
    <section class="fg-shell sb-card" id="sb-card">
      <div class="sb-head">
        <div class="sb-head-left">
          <span class="sb-head-title">${escapeHtml(t("sbConsoleTitle"))}</span>
        </div>
        <div class="sb-head-right">
          <div class="controls" aria-label="${escapeHtml(t("sbToolsGroupLabel"))}">
            <button type="button" class="btn btn-subtle btn-icon-only" id="sb-reload-panel" title="${escapeHtml(t("sbReloadPanelTitle"))}" aria-label="${escapeHtml(t("sbReloadPanelTitle"))}">${ICONS.refresh}</button>
            ${renderGithubButton()}
            ${renderLangButton()}
          </div>
        </div>
      </div>
      <div class="sb-scroll-body" id="sb-scroll-body">
        <div class="sb-meta-groups">
          <section class="sb-accounts-group" aria-label="${escapeHtml(t("tabAccounts"))}">
            <div class="sb-accounts-group-head">
              <span>${escapeHtml(t("tabAccounts"))}</span>
            </div>
            <div id="sb-agy-bar-host"></div>
            <div id="sb-account-bar-host"></div>
          </section>
          <div id="sb-status-bar-host"></div>
        </div>
        <div id="sb-agy-alert-host"></div>
        <div id="sb-tibo-alert-host"></div>
        <div id="sb-quota-guard-host"></div>
        <div id="sb-drawer-host"></div>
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

function renderStatusBanner(isRunning: boolean): void {
  const bannerHost = document.getElementById("sb-view-banner-host");
  if (!bannerHost) return;
  const isTempOverride = Boolean(currentSessionKey?.startsWith("conv-") && prefsData.has_session_override);
  const sig = isRunning
    ? `run:${runningTipIndex}`
    : `idle:${telemetryViewMode}:${Boolean(currentSessionKey)}:${isTempOverride}:${Boolean(prefsData.codex_enabled)}`;
  if (sig === lastBannerSig) return;
  lastBannerSig = sig;

  if (isRunning) {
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
    return;
  }

  if (telemetryViewMode === "session" && !currentSessionKey) {
    bannerHost.innerHTML = `<div class="sb-view-banner is-session-unbound"><span class="sb-view-banner-main"><span class="sb-chip-dot"></span><span>${escapeHtml(t("sbSessionUnboundBanner"))}</span></span></div>`;
  } else {
    bannerHost.innerHTML = "";
  }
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
  const sig = rec
    ? JSON.stringify([
        telemetryViewMode,
        currentSessionKey || "",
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
        rec.steps?.length || 0,
        rec.steps?.[rec.steps.length - 1]?.label || "",
        rec.changed_files?.length || 0,
      ])
    : JSON.stringify([
        "empty",
        telemetryViewMode,
        currentSessionKey || "",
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
    if (phaseEl) {
      phaseEl.hidden = false;
      if (!prefsData.codex_enabled) {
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
      titleEl.textContent = !prefsData.codex_enabled
        ? t("orbDisabledTitle")
        : isGuardPaused
          ? t("orbGuardPausedTitle")
          : t("orbIdle");
    }
    if (metaEl) metaEl.textContent = "";
    if (promptEl) {
      promptEl.title = "";
      if (!prefsData.codex_enabled) {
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
        promptEl.textContent = canMessage ? t("sbSessionUnboundHint") : t("sbSessionUnboundHostHint");
      }
    }
    if (tagsEl) tagsEl.innerHTML = "";
    if (progEl) progEl.innerHTML = "";
    if (stepsEl) stepsEl.innerHTML = "";
    if (filesEl) filesEl.innerHTML = "";
    if (errEl) errEl.innerHTML = "";
    if (footEl) {
      footEl.innerHTML =
        telemetryViewMode === "session" && !currentSessionKey && canMessage
          ? `<span></span><button type="button" class="btn btn-subtle" id="sb-sync-session" title="${escapeHtml(t("sbSyncSessionTitle"))}">${ICONS.refresh}<span>${escapeHtml(t("sbSyncSessionBtn"))}</span></button>`
          : "";
    }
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
    if (isOwnedByCurrentSession || telemetryViewMode === "session") {
      tagParts.push(`<span class="sb-chip is-on"><span class="sb-chip-dot"></span>${escapeHtml(t("sbSourceThisChatTag"))}</span>`);
    } else {
      const projName = projectBasename(rec.cwd);
      if (projName) {
        tagParts.push(
          `<span class="sb-chip is-muted" title="${escapeHtml(rec.cwd || projName)}">${escapeHtml(t("sbSourceProjectTag", { name: projName }))}</span>`,
        );
      } else if (!rec.session_key) {
        tagParts.push(`<span class="sb-chip is-muted">${escapeHtml(t("sbSourceUnbound"))}</span>`);
      } else {
        tagParts.push(`<span class="sb-chip is-muted">${escapeHtml(t("sbSourceOtherChatTag"))}</span>`);
      }
    }
    if (rec.model) {
      tagParts.push(`<span class="sb-chip is-custom mono">${escapeHtml(rec.model)}</span>`);
    }
    if (rec.reasoning_effort) {
      tagParts.push(
        `<span class="sb-chip">${escapeHtml(t("sbTaskEffortPrefix"))} <span class="mono">${escapeHtml(rec.reasoning_effort)}</span></span>`,
      );
    }
    tagsEl.innerHTML = tagParts.join("");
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
    if (progEl) {
      progEl.innerHTML = `<div class="dot-progress">
        <div class="dot-pill shimmer-bar" style="width:${Math.max(16, Math.round(pct * 0.45))}%;background:${tone};opacity:0.94;"></div>
        <div class="dot-ticks">${Array.from(
          { length: ticks },
          (_, i) => `<span class="dot-tick" style="${i < done ? `background:${tone};opacity:0.78;` : ""}"></span>`,
        ).join("")}</div>
        <span class="dot-progress-num mono tabular">${done}/${ticks} · ${pct}%</span>
      </div>`;
    }
  } else {
    liveStartMono = null;
    liveCallId = null;
    const ticks = 12;
    const isDone = phase === "completed";
    const done = isDone ? ticks : Math.max(1, Math.min(ticks - 1, steps.length));
    const pct = isDone ? 100 : Math.round((done / ticks) * 100);
    if (titleEl) titleEl.textContent = phaseTitle(phase, "");
    if (metaEl) metaEl.textContent = formatDuration(rec.duration_ms);
    if (progEl) {
      progEl.innerHTML = `<div class="dot-progress">
        <div class="dot-pill ${isDone ? "is-done" : "is-failed"}" style="width:${isDone ? 100 : Math.max(18, pct)}%"></div>
        ${
          isDone
            ? ""
            : `<div class="dot-ticks">${Array.from(
                { length: ticks },
                (_, i) => `<span class="dot-tick" style="${i < done ? `background:var(--fg-err);opacity:0.65;` : ""}"></span>`,
              ).join("")}</div>`
        }
        <span class="dot-progress-num mono tabular">${done}/${ticks} · ${pct}%</span>
      </div>`;
    }
  }

  if (promptEl) {
    promptEl.textContent = rec.prompt_preview || rec.progress_note || shortCwd(rec.cwd);
    promptEl.title = rec.prompt_preview || rec.cwd || "";
  }

  if (stepsEl) {
    const shown = steps.slice(-6);
    stepsEl.innerHTML = shown.length
      ? `<div class="step-list">${shown
          .map((step, i) => {
            const active = isRunning && i === shown.length - 1;
            const iconHtml = active ? stepKindIcon(step.kind) : ICONS.check;
            const iconColor = active ? tone : "var(--fg-ok)";
            return `<div class="step-item ${active ? "is-active" : ""}">
              <span class="step-icon ${active ? "is-pulse" : ""}" style="color:${iconColor};">${iconHtml}</span>
              <span class="step-label" title="${escapeHtml(step.label)}">${escapeHtml(step.label)}</span>
              <span class="mono subtle step-time">${escapeHtml(formatClockTime(step.ts))}</span>
            </div>`;
          })
          .join("")}</div>`
      : "";
  }

  if (filesEl) {
    filesEl.innerHTML =
      !isRunning && rec.changed_files?.length
        ? `<div class="sb-files"><span class="sb-files-title">${escapeHtml(t("sidebarFilesLabel"))}</span>${renderFileChips(rec.changed_files)}</div>`
        : "";
  }

  if (errEl) {
    errEl.innerHTML = rec.error ? `<div class="sb-err">${escapeHtml(rec.error)}</div>` : "";
  }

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
    footEl.innerHTML = `<span>${escapeHtml(left || rec.tool)}</span>${right}`;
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
    if (snapshot.quota && !quotaData) {
      quotaData = snapshot.quota;
      renderHeaderPills();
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
  if (snapshot.quota && !quotaData) {
    quotaData = snapshot.quota;
    renderHeaderPills();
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
  if (latest && (latest.call_id === dismissedRecordId || isSidebarQuotaFailureRecovered(latest))) {
    renderRecord(null, false, force, isSidebarQuotaFailureRecovered(latest));
    return;
  }
  renderRecord(latest, false, force);
}

function scheduleSidebarTelemetryPoll(): void {
  if (telemetryPollTimer !== null) {
    window.clearTimeout(telemetryPollTimer);
    telemetryPollTimer = null;
  }
  if (document.hidden || lifecycleAbort.signal.aborted) return;
  const delayMs = liveCallId ? 1000 : 3500;
  telemetryPollTimer = window.setTimeout(() => {
    telemetryPollTimer = null;
    if (!document.hidden && !lifecycleAbort.signal.aborted) {
      void fetchTelemetry();
    }
  }, delayMs);
}

async function fetchTelemetry(): Promise<void> {
  const mode = telemetryViewMode;
  const boundKey = currentSessionKey;
  if (mode === "session" && !boundKey) {
    renderState();
    return;
  }
  const seq = ++telemetryReqSeq;
  try {
    const args: Record<string, unknown> =
      mode === "all"
        ? { limit: 30, session_only: false }
        : { limit: 30, session_key: boundKey, session_only: true };
    const res = await app.callServerTool({
      name: "codex_get_telemetry",
      arguments: args,
    });
    if (seq !== telemetryReqSeq || telemetryViewMode !== mode) return;
    if (mode === "session" && currentSessionKey !== boundKey) return;
    const data = extractStructuredPayload<TelemetrySnapshot>(res);
    if (data) {
      snapshot = data;
      renderState();
    }
  } catch {
    // Ignore transient polling failures.
  } finally {
    scheduleSidebarTelemetryPoll();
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
    const vg = (document.getElementById("sb-guard-5h-pct") as HTMLInputElement | null)?.value;
    if (vg !== undefined && vg !== "" && Number.isFinite(Number(vg))) {
      draftPrefs.quota_guard_5h_min_remaining_percent = Number(vg);
    }
    const tiboChk = document.getElementById("sb-tibo-enable-chk") as HTMLInputElement | null;
    if (tiboChk) draftPrefs.tibo_monitor_enabled = tiboChk.checked;
    const cardSel = document.getElementById("sb-credit-select") as HTMLSelectElement | null;
    if (cardSel) selectedCreditId = cardSel.value;
    syncResetScenariosFromDom(draftPrefs.reset_credit_policy.scenarios, "sb");
  } else if (activeDrawer === "model") {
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

async function fetchQuota(force = false): Promise<void> {
  if (!prefsData.codex_enabled) return;
  try {
    const args: Record<string, unknown> = { force };
    if (currentSessionKey) args.session_key = currentSessionKey;
    const res = await app.callServerTool({ name: "codex_app_quota", arguments: args });
    const data = extractStructuredPayload<QuotaPayload>(res);
    if (data) {
      quotaData = data;
      const g = data.quota_guard;
      const nextGuardKey = `${Boolean(g?.paused)}|${g?.strategy_tier || ""}|${g?.resets_at ?? ""}`;
      if (nextGuardKey !== lastQuotaGuardKey) {
        lastQuotaGuardKey = nextGuardKey;
        if (currentSessionKey && prefsData.has_session_override && prefsData.codex_enabled) {
          void syncConversationContext(prefsData);
        }
      }
      renderHeaderPills();
      renderState(true);
      if ((activeDrawer === "quota" || activeDrawer === "accounts") && (force || !isEditingDrawer())) {
        syncDraftFromDom();
        renderDrawer();
      }
    }
  } catch {
    // Ignore transient quota read failures.
  }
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

async function fetchAccountPool(): Promise<void> {
  accountPoolLoading = true;
  try {
    const res = await app.callServerTool({ name: "codex_app_accounts_status", arguments: {} });
    const toolErr = extractToolError(res);
    if (toolErr) {
      accountPoolError = toolErr;
    } else {
      const data = extractStructuredPayload<AccountPoolPayload>(res);
      if (data) {
        accountPoolData = data;
        accountPoolError = null;
        syncLoginPollingFromPool(data);
      }
    }
  } catch (err) {
    accountPoolError = extractToolError(null, err) || "Unavailable";
  } finally {
    accountPoolLoading = false;
    renderHeaderPills();
    if ((activeDrawer === "accounts" || activeDrawer === "quota") && !isEditingDrawer()) renderDrawer();
  }
}

async function fetchTiboStatus(force = false): Promise<void> {
  if (tiboChecking) return;
  tiboChecking = true;
  if (activeDrawer === "quota") renderDrawer();
  try {
    const res = await app.callServerTool({ name: "codex_app_tibo_status", arguments: { force } });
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
  }
}

async function fetchPrefs(resetDraft = false): Promise<void> {
  const seq = ++prefsReqSeq;
  const sessionKey = currentSessionKey;
  if (resetDraft) {
    prefsLoading = true;
    prefsLoadFailed = false;
    if (activeDrawer === "model") renderDrawer();
  }
  try {
    const res = await app.callServerTool({
      name: "codex_app_get_prefs",
      arguments: sessionKey ? { session_key: sessionKey } : {},
    });
    if (seq !== prefsReqSeq) return;
    const data = extractStructuredPayload<UserPrefsPayload>(res);
    if (data && !res?.isError) {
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
      const keepLocalDraft = !resetDraft && hasActiveDrawerUnsavedChanges();
      if ((resetDraft || !activeDrawer) && !keepLocalDraft) {
        draftPrefs = structuredClone(prefsData);
      }
      renderHeaderPills();
      if (switchedDefaultView || prefsData.codex_enabled !== prevEnabled) {
        renderState(true);
        if (switchedDefaultView && (telemetryViewMode === "all" || currentSessionKey)) {
          void fetchTelemetry();
        }
      }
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
        if (!resetDraft && !prefsLoadFailed) syncDraftFromDom();
        renderDrawer();
      }
      agyCtrl.render();
    }
  }
}

async function fetchModels(forceForEnable = false): Promise<void> {
  if (!forceForEnable && !prefsData.codex_enabled) return;
  const sessionKey = currentSessionKey;
  try {
    const res = await app.callServerTool({
      name: "codex_app_models",
      arguments: sessionKey ? { session_key: sessionKey } : {},
    });
    const data = extractStructuredPayload<ModelListPayload>(res);
    if (data?.models?.length) {
      modelList = data.models;
      if (activeDrawer === "model") {
        syncDraftFromDom();
        renderDrawer();
      }
    }
  } catch {
    // Ignore transient model list errors.
  }
}

async function savePrefs(
  payload: Record<string, unknown>,
  options: { accountOnly?: boolean; strategyOnly?: boolean; toastOnSuccess?: string } = {},
): Promise<boolean> {
  const seq = options.accountOnly ? prefsReqSeq : ++prefsReqSeq;
  const saveId = options.accountOnly ? 0 : ++latestSessionSaveId;
  const targetKey = typeof payload.session_key === "string" && payload.session_key.trim() ? payload.session_key.trim() : null;
  const saveRecord = options.accountOnly ? null : { saveId, payload: structuredClone(payload), options, targetKey };
  if (saveRecord) {
    inFlightSessionSave = saveRecord;
    if (activeDrawer === "model") renderDrawer();
  }
  try {
    const res = await app.callServerTool({ name: "codex_app_set_prefs", arguments: payload });
    if (saveRecord && inFlightSessionSave === saveRecord) {
      inFlightSessionSave = null;
    }
    if (!options.accountOnly && seq !== prefsReqSeq) {
      if (
        saveRecord &&
        saveRecord.saveId === latestSessionSaveId &&
        currentSessionKey &&
        targetKey &&
        targetKey !== currentSessionKey &&
        targetKey.startsWith("conv-")
      ) {
        // First-bind arrived while the latest temporary conv-* save was in flight:
        // replay onto the permanent key first, and only remove the temp key after permanent write succeeds.
        const replayedOk = await savePrefs({ ...saveRecord.payload, session_key: currentSessionKey }, options);
        if (replayedOk) {
          await app
            .callServerTool({
              name: "codex_app_set_prefs",
              arguments: { session_key: targetKey, reset_session_override: true },
            })
            .catch(() => {});
        }
        return replayedOk;
      }
      if (activeDrawer === "model") renderDrawer();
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
      } else if (options.strategyOnly) {
        prefsLoadFailed = false;
        prefsData = normalized;
        if (normalized.session_key) {
          const hadKey = Boolean(currentSessionKey);
          currentSessionKey = normalized.session_key;
          saveSessionStorageKey(SIDEBAR_SESSION_STORAGE, currentSessionKey);
          if (!hadKey && telemetryViewMode === "session") {
            void fetchTelemetry();
          }
        }
        if (normalized.has_session_override && currentSessionKey?.startsWith("conv-")) {
          saveSessionStorageKey(SIDEBAR_TEMP_OVERRIDE_STORAGE, currentSessionKey);
        }
        draftPrefs.delegation_strategy = normalized.delegation_strategy;
        contextSynced = await syncConversationContext(prefsData);
        contextClearPending = !prefsData.has_session_override ? !contextSynced : false;
      } else {
        const savedRightDraft = keepRightDraft
          ? {
              quota_guard_5h_min_remaining_percent: draftPrefs.quota_guard_5h_min_remaining_percent,
              tibo_monitor_enabled: draftPrefs.tibo_monitor_enabled,
              reset_credit_policy: structuredClone(draftPrefs.reset_credit_policy),
            }
          : null;
        prefsLoadFailed = false;
        prefsData = normalized;
        if (normalized.session_key) {
          const hadKey = Boolean(currentSessionKey);
          currentSessionKey = normalized.session_key;
          saveSessionStorageKey(SIDEBAR_SESSION_STORAGE, currentSessionKey);
          if (!hadKey && telemetryViewMode === "session") {
            void fetchTelemetry();
          }
        }
        if (normalized.has_session_override && currentSessionKey?.startsWith("conv-")) {
          saveSessionStorageKey(SIDEBAR_TEMP_OVERRIDE_STORAGE, currentSessionKey);
        } else if (!normalized.has_session_override) {
          saveSessionStorageKey(SIDEBAR_TEMP_OVERRIDE_STORAGE, null);
          if (currentSessionKey?.startsWith("conv-")) {
            currentSessionKey = null;
            saveSessionStorageKey(SIDEBAR_SESSION_STORAGE, null);
          }
        }
        draftPrefs = structuredClone(prefsData);
        if (savedRightDraft) {
          draftPrefs.quota_guard_5h_min_remaining_percent = savedRightDraft.quota_guard_5h_min_remaining_percent;
          draftPrefs.tibo_monitor_enabled = savedRightDraft.tibo_monitor_enabled;
          draftPrefs.reset_credit_policy = savedRightDraft.reset_credit_policy;
        }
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
        return false;
      }
      showToast(options.toastOnSuccess || t("sbSavedToast"));
      return true;
    } else {
      const errText = Array.isArray(res?.content)
        ? String((res.content[0] as { text?: string } | undefined)?.text || "")
        : "";
      if (activeDrawer === "model" || activeDrawer === "quota") renderDrawer();
      showToast(errText ? `${t("sbSaveFailed")}: ${errText.slice(0, 80)}` : t("sbSaveFailed"));
      return false;
    }
  } catch (err) {
    if (saveRecord && inFlightSessionSave === saveRecord) {
      inFlightSessionSave = null;
      if (activeDrawer === "model") renderDrawer();
    }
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
      name: "codex_app_consume_reset_credit",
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
    if (data?.quota) {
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
            name: "codex_app_accounts_remove",
            arguments: { account_id: accId, priority: pri },
          });
          const err = extractToolError(res);
          if (err) showToast(err, true);
          else {
            const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
            if (data?.pool) accountPoolData = data.pool;
            showToast(t("accRemovedToast"));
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
  if (button.dataset.codexAutoToggle === "sb") {
    if (accountBusy) return;
    accountBusy = true;
    renderDrawer();
    try {
      const next = !(prefsData.account_rotation_enabled !== false);
      await savePrefs({ account_rotation_enabled: next }, { accountOnly: true, toastOnSuccess: t("agyToastAutoSaved") });
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.dataset.codexProactiveToggle === "sb") {
    if (accountBusy || prefsData.account_rotation_enabled === false) return;
    accountBusy = true;
    renderDrawer();
    try {
      const next = !Boolean(prefsData.account_proactive_earliest_reset);
      await savePrefs({ account_proactive_earliest_reset: next }, { accountOnly: true, toastOnSuccess: t("agyToastAutoSaved") });
    } finally {
      accountBusy = false;
      renderHeaderPills();
      renderDrawer();
    }
    return;
  }
  if (button.id === "sb-reload-panel") {
    triggerButtonSpin(button);
    let uiReloadStatus: "hot" | "up_to_date" | "unsupported" = "unsupported";
    try {
      type BundleChunk = {
        ok?: boolean;
        build_hash?: string;
        chunk_index?: number;
        total_chunks?: number;
        chunk?: string;
      };
      const firstRes = await app.callServerTool({
        name: "codex_app_health",
        arguments: { ui_bundle: "sidebar", chunk_index: 0 },
      });
      if (!firstRes?.isError) {
        const first = extractStructuredPayload<BundleChunk>(firstRes);
        if (first?.ok && typeof first.chunk === "string" && first.build_hash) {
          const loadedHash = hotWin.__CODEX_SIDEBAR_HASH__ || currentBuildHash;
          if (loadedHash && first.build_hash === loadedHash) {
            uiReloadStatus = "up_to_date";
          } else {
            const totalChunks = Math.max(1, Number(first.total_chunks || 1));
            const parts: string[] = [first.chunk];
            if (totalChunks > 1) {
              const rest = await Promise.all(
                Array.from({ length: totalChunks - 1 }, (_, i) =>
                  app.callServerTool({
                    name: "codex_app_health",
                    arguments: { ui_bundle: "sidebar", chunk_index: i + 1 },
                  }),
                ),
              );
              for (const r of rest) {
                const payload = extractStructuredPayload<BundleChunk>(r);
                if (!payload?.ok || typeof payload.chunk !== "string") {
                  throw new Error("Incomplete UI bundle chunk");
                }
                parts.push(payload.chunk);
              }
            }
            const freshJs = parts.join("");
            if (freshJs.length > 1000) {
              cleanupSidebarLifecycle();
              hotWin.__CODEX_SIDEBAR_HASH__ = first.build_hash;
              hotWin.__CODEX_SIDEBAR_HOT__ = {
                app,
                hostContext: app.getHostContext(),
                sessionKey: currentSessionKey,
                activeDrawer,
                telemetryViewMode,
                hasUserToggledView,
                reloaded: true,
              };
              document.querySelectorAll('script[data-sb-hot="1"]').forEach((el) => el.remove());
              const script = document.createElement("script");
              script.type = "module";
              script.dataset.sbHot = "1";
              script.textContent = freshJs;
              document.body.appendChild(script);
              return;
            }
          }
        }
      }
    } catch {
      uiReloadStatus = "unsupported";
    }
    mountShell();
    await Promise.allSettled([
      fetchPrefs(false),
      fetchTelemetry(),
      fetchQuota(true),
      fetchAccountPool(),
      fetchTiboStatus(true),
    ]);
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
        name: "codex_app_accounts_import",
        arguments: { browser_login: true },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
        if (data?.pool) {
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
        name: "codex_app_accounts_import",
        arguments: { cancel_login: true },
      });
      const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
      if (data?.pool) {
        accountPoolData = data.pool;
        syncLoginPollingFromPool(data.pool);
      }
      showToast(t("accLoginCancelledToast"));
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
      const res = await app.callServerTool({ name: "codex_app_accounts_switch", arguments: { account_id: "__best__" } });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ active_account?: { label?: string }; pool?: AccountPoolPayload }>(res);
        if (data?.pool) accountPoolData = data.pool;
        showToast(t("accSwitchedBestToast", { label: data?.active_account?.label || "" }));
        await fetchQuota(true);
        await fetchAccountPool();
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
      const res = await app.callServerTool({ name: "codex_app_accounts_switch", arguments: { account_id: accId } });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ active_account?: { label?: string }; pool?: AccountPoolPayload }>(res);
        if (data?.pool) accountPoolData = data.pool;
        showToast(t("accSwitchedToast", { label: data?.active_account?.label || accId }));
        await fetchQuota(true);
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
      const res = await app.callServerTool({ name: "codex_app_accounts_remove", arguments: { account_id: accId } });
      const err = extractToolError(res);
      if (err) showToast(err, true);
      else {
        const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
        if (data?.pool) accountPoolData = data.pool;
        showToast(t("accRemovedToast"));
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
  if (button.id === "sb-tibo-refresh-quota") {
    triggerButtonSpin(button);
    await fetchQuota(true);
    showToast(t("updated"));
    return;
  }
  if (button.id === "sb-tibo-check-now") {
    triggerButtonSpin(button);
    await fetchTiboStatus(true);
    showToast(t("updated"));
    return;
  }
  if (button.dataset.tiboDismiss) {
    const postId = button.dataset.tiboDismiss;
    try {
      const res = await app.callServerTool({ name: "codex_app_tibo_dismiss", arguments: { post_id: postId } });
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
    if (nextMode !== telemetryViewMode) {
      telemetryViewMode = nextMode;
      ++telemetryReqSeq;
      snapshot = null;
      displayedRecord = null;
      liveCallId = null;
      liveStartMono = null;
      renderState(true);
      void fetchTelemetry();
    }
    return;
  }
  if (button.id === "sb-agy-alert-offload") {
    await agyCtrl.triggerOffload();
    renderHeaderPills();
    return;
  }
  if (button.id === "sb-agy-alert-open") {
    if (!(await confirmDiscardSidebarChanges())) return;
    activeDrawer = "agy";
    confirmResetOpen = false;
    draftPrefs = structuredClone(prefsData);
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
      if (nextTab === "quota") {
        void fetchQuota(false);
        void fetchAccountPool();
      } else {
        void fetchAccountPool();
        if (prefsData.codex_enabled) void fetchQuota(false);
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
    renderHeaderPills();
    renderDrawer();
    if (activeDrawer === "agy") {
      void agyCtrl.fetchOverview(false);
    }
    if (activeDrawer === "accounts") {
      void fetchAccountPool();
      if (prefsData.codex_enabled) void fetchQuota(false);
    }
    if (activeDrawer === "quota") {
      void fetchQuota(false);
      void fetchAccountPool();
    }
    if (activeDrawer === "model") {
      void fetchPrefs(false).then(() => {
        if (prefsData.codex_enabled && !modelList.length) void fetchModels(false);
      });
    }
    return;
  }
  if (button.dataset.setEnabled !== undefined) {
    syncDraftFromDom();
    const nextEnabled = button.dataset.setEnabled !== "false";
    draftPrefs.codex_enabled = nextEnabled;
    renderDrawer();
    if (nextEnabled && !modelList.length) void fetchModels(true);
    return;
  }
  if (button.id === "sb-discard-model-prefs") {
    draftPrefs.codex_enabled = prefsData.codex_enabled;
    draftPrefs.delegation_strategy = prefsData.delegation_strategy;
    draftPrefs.quota_exhausted_behavior = prefsData.quota_exhausted_behavior;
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
    renderHeaderPills();
    renderDrawer();
    return;
  }
  if (button.dataset.setStrategy) {
    syncDraftFromDom();
    draftPrefs.delegation_strategy = button.dataset.setStrategy === "codex_first" ? "codex_first" : "balanced";
    renderDrawer();
    return;
  }
  if (button.dataset.setExhausted) {
    syncDraftFromDom();
    draftPrefs.quota_exhausted_behavior = button.dataset.setExhausted === "ask_user" ? "ask_user" : "auto_handback";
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
    const guardPct = Number(draftPrefs.quota_guard_5h_min_remaining_percent ?? 5);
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
    if (
      !validScenarios ||
      !Number.isFinite(reserve) || reserve < 0 || reserve > 20 ||
      !Number.isFinite(guardPct) || guardPct < 0 || guardPct > 50
    ) {
      showToast(t("sbScenarioEmptyErr"));
      return;
    }
    await savePrefs(
      {
        quota_guard_5h_min_remaining_percent: Math.round(guardPct),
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
    if (!currentSessionKey) {
      if (contextClearPending) {
        const cleared = await syncConversationContext(prefsData);
        contextClearPending = !cleared;
        renderDrawer();
        showToast(cleared ? t("sbResetSessionDone") : t("sbContextBindFailed"));
      }
      return;
    }
    await savePrefs(
      { session_key: currentSessionKey, reset_session_override: true },
      { toastOnSuccess: t("sbResetSessionDone") },
    );
    return;
  }
  if (button.id === "sb-save-model-prefs") {
    if (inFlightSessionSave) return;
    ++prefsReqSeq;
    prefsLoading = false;
    prefsLoadFailed = false;
    telemetryViewMode = "session";
    hasUserToggledView = true;
    hasAppliedDefaultView = true;
    renderViewControls();
    const sessionKey = currentSessionKey || generateSessionKey();
    if (!draftPrefs.codex_enabled) {
      await savePrefs({
        session_key: sessionKey,
        codex_enabled: false,
      });
      return;
    }
    if (draftPrefs.mode === "manual") {
      const m = (document.getElementById("sb-manual-model") as HTMLSelectElement | null)?.value || "gpt-6.2-sol";
      const e = (document.getElementById("sb-manual-effort") as HTMLSelectElement | null)?.value || "medium";
      await savePrefs({
        session_key: sessionKey,
        codex_enabled: true,
        delegation_strategy: draftPrefs.delegation_strategy,
        quota_exhausted_behavior: draftPrefs.quota_exhausted_behavior || "auto_handback",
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
        codex_enabled: true,
        delegation_strategy: draftPrefs.delegation_strategy,
        quota_exhausted_behavior: draftPrefs.quota_exhausted_behavior || "auto_handback",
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
    await app.callServerTool({ name: "codex_cancel_task", arguments: { job_id: cancelJobId } });
    showToast(t("cancelledToast"));
    await fetchTelemetry();
  }
}, { signal: lifecycleAbort.signal });

onLangChange(() => mountShell());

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
    if (!document.hidden && prefsData.codex_enabled) {
      const resetsAt = quotaData?.quota_guard?.paused ? quotaData.quota_guard.resets_at : null;
      const forceAfterReset = Boolean(resetsAt && Date.now() / 1000 >= resetsAt);
      void fetchQuota(forceAfterReset);
    }
  }, 60000),
  window.setInterval(() => {
    if (!document.hidden && prefsData.tibo_monitor_enabled !== false) {
      void fetchTiboStatus(false);
    }
  }, 3 * 60 * 60 * 1000),
  window.setInterval(() => {
    if (!document.hidden && !activeDrawer) void fetchPrefs(false);
  }, 15000),
);

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    void fetchTelemetry();
    void agyCtrl.fetchOverview(true);
    agyCtrl.syncPolling();
    if (prefsData.codex_enabled) {
      const resetsAt = quotaData?.quota_guard?.paused ? quotaData.quota_guard.resets_at : null;
      void fetchQuota(Boolean(resetsAt && Date.now() / 1000 >= resetsAt));
    }
    if (prefsData.tibo_monitor_enabled !== false) void fetchTiboStatus(false);
    if (!activeDrawer) void fetchPrefs(false);
  } else {
    agyCtrl.stopPolling();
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
      name: "codex_app_adopt_session",
      arguments: { session_key: permanentKey, adopt_session_key: tempKey },
    });
    if (seq !== prefsReqSeq) return;
    const data = extractStructuredPayload<UserPrefsPayload>(res);
    if (data && !res?.isError) {
      const normalized = normalizePrefs(data);
      const keepOpenDraft = hasActiveDrawerUnsavedChanges();
      prefsData = normalized;
      if (!keepOpenDraft) {
        draftPrefs = structuredClone(normalized);
      }
      currentSessionKey = permanentKey;
      saveSessionStorageKey(SIDEBAR_SESSION_STORAGE, permanentKey);
      saveSessionStorageKey(SIDEBAR_TEMP_OVERRIDE_STORAGE, null);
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

app.ontoolresult = (result) => {
  const data = extractStructuredPayload<
    TelemetrySnapshot & {
      session_key?: string | null;
      prefs?: Partial<UserPrefsPayload>;
      account_pool?: AccountPoolPayload | null;
    }
  >(result);
  if (!data) return;
  if (data.account_pool) {
    accountPoolData = data.account_pool;
    accountPoolError = null;
    syncLoginPollingFromPool(data.account_pool);
    renderHeaderPills();
    if (activeDrawer === "accounts") renderDrawer();
  }

  const incomingKey =
    typeof data.session_key === "string" && data.session_key.trim()
      ? data.session_key.trim()
      : typeof data.prefs?.session_key === "string" && data.prefs.session_key.trim()
        ? data.prefs.session_key.trim()
        : null;

  // Ignore late unbound `{}` tool results once this pane is already bound to a conversation.
  if (!incomingKey && currentSessionKey) {
    return;
  }

  const incomingDefaultView: TelemetryViewMode | null =
    data.prefs?.sidebar_default_view === "session"
      ? "session"
      : data.prefs?.sidebar_default_view === "all"
        ? "all"
        : null;
  if (incomingDefaultView && !hasAppliedDefaultView) {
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
  const storedTempKey = loadSessionStorageKey(SIDEBAR_TEMP_OVERRIDE_STORAGE);
  const candidateTempKey =
    prevKey && prevKey.startsWith("conv-") && prevHadOverride
      ? prevKey
      : storedTempKey && storedTempKey.startsWith("conv-")
        ? storedTempKey
        : null;

  let shouldRepollAll = false;
  if (incomingKey) {
    // Always invalidate in-flight polling requests so stale polls cannot overwrite a fresher tool result.
    ++telemetryReqSeq;
    const effectiveDefaultView = incomingDefaultView ?? (hasAppliedDefaultView ? prefsData.sidebar_default_view : null);
    if (!hasUserToggledView && effectiveDefaultView === "session") {
      telemetryViewMode = "session";
    }
    if (incomingKey !== prevKey) {
      currentSessionKey = incomingKey;
      saveSessionStorageKey(SIDEBAR_SESSION_STORAGE, incomingKey);
      if (telemetryViewMode === "session") {
        snapshot = null;
        displayedRecord = null;
        currentCwd = "";
        currentThreadId = "";
        liveCallId = null;
        liveStartMono = null;
      }
    }
    if (telemetryViewMode === "session") {
      snapshot = data;
    } else {
      shouldRepollAll = true;
    }
  }

  // Self-heal Bug 3: if a permanent conversation key arrives with no override yet, while this sidebar
  // holds a pending temporary `conv-*` override (e.g. codex_enabled=false), adopt it atomically instead
  // of overwriting the UI with global defaults!
  if (
    incomingKey &&
    !incomingKey.startsWith("conv-") &&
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
      prefsData = normalizePrefs(data.prefs);
      if (incomingKey && !incomingKey.startsWith("conv-") && prefsData.has_session_override) {
        saveSessionStorageKey(SIDEBAR_TEMP_OVERRIDE_STORAGE, null);
      }
      const keepOpenDraft = hasActiveDrawerUnsavedChanges();
      if (!hasPendingUserSave && !keepOpenDraft && (!activeDrawer || wasLoading || currentSessionKey !== prevKey)) {
        draftPrefs = structuredClone(prefsData);
      }
      renderHeaderPills();
      if (activeDrawer) renderDrawer();
      if (!hasPendingUserSave && currentSessionKey && currentSessionKey !== prevKey) {
        void syncConversationContext(prefsData);
      }
    } else if (incomingKey && !hasPendingUserSave) {
      void fetchPrefs(true);
    }
  }
  renderState(true);
  if (shouldRepollAll) {
    void fetchTelemetry();
  } else if (telemetryViewMode === "all" || currentSessionKey) {
    scheduleSidebarTelemetryPoll();
  }
};

app.onhostcontextchanged = (ctx) => {
  applyThemeFromContext(ctx);
  orb?.redraw();
};

mountShell();
if (!hotState) {
  await app.connect();
}
applyThemeFromContext(hotState?.hostContext ?? app.getHostContext());
orb?.redraw();
renderState(true);
void fetchTelemetry();
void agyCtrl.fetchOverview(true);
void fetchPrefs().then(() => {
  if (prefsData.codex_enabled) {
    void fetchQuota(false);
  }
  void fetchAccountPool();
  if (prefsData.tibo_monitor_enabled !== false) {
    void fetchTiboStatus(false);
  }
});
if (hotState?.reloaded) {
  showToast(t("sbReloadedToast"));
}
