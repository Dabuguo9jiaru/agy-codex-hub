import "./zod-csp.js";
import { App } from "@modelcontextprotocol/ext-apps";
import { AGY_ACCOUNTS_CSS, AgyAccountsController } from "./agy-accounts.js";
import { onLangChange, t, toggleLang } from "./i18n.js";
import { ICONS, stepKindIcon } from "./icons.js";
import { renderLightMarkdown } from "./markdown.js";
import { ParticleOrb, resolveOrbPhase, type OrbState } from "./particle-orb.js";
import { formatPublicToolName, isCodexAskTool, MCP_TOOLS } from "./tool-names.js";
import {
  APP_VERSION,
  applyThemeFromContext,
  clampQuotaRaw,
  CODEX_MARK_SVG,
  collectWarmupDraftFromDom,
  confirmDialog,
  copyWithFeedback,
  DEFAULT_REASONING_EFFORTS,
  defaultConditionForMetric,
  escapeHtml,
  extractStructuredPayload,
  extractToolError,
  flashCopyButton,
  formatClockTime,
  formatDuration,
  formatQuotaPct,
  formatQuotaWindowTitle,
  formatRelativeAge,
  formatTokens,
  FROSTED_BASE_CSS,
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
  pulseReloaded,
  renderAccountPoolPanel,
  renderColorizedDiff,
  renderEffortPips,
  renderFileChips,
  renderGithubButton,
  renderLangButton,
  renderModelBadge,
  renderResetScenarioBuilder,
  renderStepsStrip,
  renderTiboInsightsCard,
  renderTiboSaysBadge,
  renderTokenBreakdown,
  renderTokenVial,
  renderTrackBadge,
  saveScopedPendingRedeemKey,
  SHIELD_SVG,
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
  type HealthPayload,
  type ModelListPayload,
  type QuotaPayload,
  type QuotaWindow,
  type ResetCreditMetric,
  type TelemetryDay,
  type TelemetryRecord,
  type TelemetrySnapshot,
  type ThreadListPayload,
  type TiboMonitorPayload,
  type UpdateStatusPayload,
  type UserPrefsPayload,
} from "./shared.js";

const DASHBOARD_CSS = `
${FROSTED_BASE_CSS}
${AGY_ACCOUNTS_CSS}
body { padding: clamp(10px, 2vw, 20px); }
.dash-wrap { container-type: inline-size; max-width: 1080px; margin: 0 auto; }
.dash { display: grid; gap: 12px; }
.dash h1, .dash h2, .dash h3, .dash p { margin: 0; }
.topbar-inner { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px 12px; padding: 12px 15px; }
.brand h1 { font-size: var(--fg-fs-lg); font-weight: var(--fg-w-semibold); letter-spacing: -0.01em; }
.topbar-tabs { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 0 15px; border-top: 1px solid var(--fg-border); }
.nav-tabs { display: flex; gap: 18px; }
.nav-tab {
  position: relative; display: inline-flex; align-items: center; gap: 6px;
  padding: 9px 2px; border: 0; background: transparent;
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: var(--fg-fs-base); font-weight: var(--fg-w-medium); line-height: 1.25; cursor: pointer;
  transition: color 150ms ease;
}
.nav-tab:hover { color: var(--fg-text); }
.nav-tab[aria-selected="true"] { color: var(--fg-text); font-weight: var(--fg-w-semibold); }
.nav-tab[aria-selected="true"]::after {
  content: ""; position: absolute; left: 0; right: 0; bottom: -1px; height: 2px;
  border-radius: 2px; background: var(--fg-accent);
}
.dashboard-tab { display: grid; gap: 12px; min-width: 0; }
.dashboard-tab[hidden], .section[hidden], [hidden] { display: none !important; }
#live-overview:empty { display: none; }
.section { display: grid; gap: 11px; padding: 14px 15px; }
.section-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
.section-title { display: inline-flex; align-items: center; gap: 7px; }
.section-title .icon-md, .section-title .icon-sm { color: var(--fg-accent); opacity: 0.9; }
.section h2 { font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); letter-spacing: -0.005em; }

.kpi-grid { display: grid; gap: 10px; grid-template-columns: repeat(4, minmax(0, 1fr)); }
.kpi-card { display: grid; align-content: start; gap: 4px; padding: 13px 14px; }
.kpi-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.kpi-card h2 { color: var(--fg-muted); font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); }
.kpi-icon { color: var(--fg-muted); opacity: 0.48; transition: opacity 180ms ease, color 180ms ease, transform 180ms ease; }
.kpi-card:hover .kpi-icon { opacity: 0.95; color: var(--fg-accent); transform: scale(1.07); }
.kpi-value { font-family: var(--fg-mono); font-size: var(--fg-fs-xl); font-weight: var(--fg-w-bold); line-height: 1.2; overflow-wrap: anywhere; padding-top: 2px; }
.kpi-model { font-size: var(--fg-fs-lg); }
.kpi-foot { font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.kpi-card .vial-track { margin: 4px 0 2px; }

.bento { display: grid; gap: 12px; grid-template-columns: minmax(0, 7fr) minmax(0, 5fr); align-items: stretch; }
.bento-col { display: grid; gap: 12px; min-width: 0; }
#overview-chart { height: 100%; }
#overview-chart > .section { height: 100%; display: flex; flex-direction: column; }

.call, .local-model, .thread, .hist-row {
  min-width: 0; padding: 10px 12px;
  border: 1px solid var(--fg-border); border-radius: var(--fg-radius-sm);
  background: var(--fg-surface-2);
}
.call { display: grid; gap: 8px; border-color: color-mix(in srgb, var(--fg-warn) 32%, var(--fg-border)); }
.call-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px 10px; }
.call p, .hist-body p, .local-model p { white-space: pre-wrap; overflow-wrap: anywhere; font-size: var(--fg-fs-base); line-height: var(--fg-lh-base); }
.call-meta { font-size: var(--fg-fs-sm); color: var(--fg-muted); }

.orb-hero { display: grid; gap: 11px; padding: 14px 15px; min-width: 0; overflow: hidden; }
.orb-hero > * { min-width: 0; }
.orb-scope-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
  padding-bottom: 8px; border-bottom: 1px solid var(--fg-border); min-width: 0; overflow: hidden;
}
.orb-scope-chips { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; min-width: 0; max-width: 100%; }
.orb-scope-chip {
  display: inline-flex; align-items: center; gap: 5px;
  max-width: min(240px, 100%); height: 24px; padding: 0 9px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  color: var(--fg-muted); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease, color 140ms ease;
}
.orb-scope-chip:hover { color: var(--fg-text); border-color: var(--fg-border-strong); }
.orb-scope-chip.is-active {
  background: color-mix(in srgb, var(--fg-accent) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 42%, var(--fg-border));
  color: var(--fg-accent); font-weight: var(--fg-w-semibold);
}
.orb-scope-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.orb-scope-dot {
  width: 6px; height: 6px; border-radius: 50%; flex: none;
  background: var(--fg-ok); box-shadow: 0 0 0 2px color-mix(in srgb, var(--fg-ok) 22%, transparent);
}
.orb-scope-hint {
  font-size: var(--fg-fs-xs); color: var(--fg-subtle); flex: none;
  padding: 2px 7px; border-radius: 999px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.orb-hero-top { display: flex; align-items: center; gap: 12px; min-width: 0; }
.orb-canvas-wrap { width: 42px; height: 42px; flex: none; display: grid; place-items: center; }
.orb-head-info { flex: 1; min-width: 0; display: grid; gap: 3px; }
.orb-title-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; overflow: hidden; }
.orb-title-left { display: inline-flex; align-items: center; gap: 7px; min-width: 0; flex-wrap: wrap; }
.orb-title-right { display: inline-flex; align-items: center; gap: 7px; flex: none; }
.orb-title { font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); color: var(--fg-text); letter-spacing: -0.01em; }
.phase-chip {
  display: inline-flex; align-items: center; padding: 1.5px 8px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
}
.orb-pct { font-size: var(--fg-fs-sm); color: var(--fg-muted); flex: none; }
.orb-sub { font-size: var(--fg-fs-sm); color: var(--fg-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.dot-progress { display: flex; align-items: center; gap: 6px; padding: 2px 0; }
.dot-pill {
  height: 6px; border-radius: 999px;
  background: var(--fg-text); opacity: 0.72;
  transition: width 280ms cubic-bezier(.22,1,.36,1), background 200ms ease;
}
.dot-ticks { display: flex; flex: 1; justify-content: space-between; align-items: center; gap: 4px; }
.dot-tick { width: 3.5px; height: 3.5px; border-radius: 50%; background: var(--fg-border-strong); }

.orb-step-list { display: grid; gap: 3px; }
.orb-step-item {
  display: flex; align-items: center; gap: 8px;
  padding: 5px 8px; border-radius: 8px;
  font-size: var(--fg-fs-base); color: var(--fg-muted);
}
.orb-step-item.is-active { background: var(--fg-surface-2); color: var(--fg-text); font-weight: var(--fg-w-medium); }
.orb-step-icon { width: 15px; height: 15px; flex: none; display: grid; place-items: center; }
.orb-step-icon.is-pulse { animation: fg-step-pulse 1.5s ease-in-out infinite; }
@keyframes fg-step-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.42; } }
.orb-step-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.orb-hero-foot {
  display: flex; justify-content: space-between; align-items: center; gap: 8px;
  padding-top: 8px; border-top: 1px solid var(--fg-border);
  font-size: var(--fg-fs-xs); color: var(--fg-subtle);
}

.chart-stage { position: relative; flex: 1; display: flex; flex-direction: column; padding: 18px 0 4px; min-height: 176px; }
.chart-gridlines {
  position: absolute; left: 0; right: 0; top: 36px; bottom: 26px;
  display: flex; flex-direction: column; justify-content: space-between; pointer-events: none;
}
.chart-gridlines i { display: block; border-top: 1px dashed var(--fg-border); }
.chart-bars { position: relative; z-index: 1; flex: 1; display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 8px; align-items: end; }
.chart-col { position: relative; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; gap: 6px; height: 100%; }
.chart-val { font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.chart-col.is-today .chart-val { color: var(--fg-text); font-weight: var(--fg-w-semibold); }
.chart-bar-wrap { width: 100%; flex: 1; min-height: 110px; display: flex; align-items: flex-end; justify-content: center; }
.chart-bar {
  width: 100%; max-width: 28px; border-radius: 7px 7px 3px 3px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--fg-bar-1) 56%, var(--fg-surface-2)), color-mix(in srgb, var(--fg-bar-1) 34%, var(--fg-surface-2)));
  transition: height 260ms cubic-bezier(.22,1,.36,1), filter 160ms ease, transform 160ms ease;
}
.chart-col.is-today .chart-bar {
  background: linear-gradient(180deg, var(--fg-bar-1), color-mix(in srgb, var(--fg-bar-1) 78%, #1d4ed8));
}
.chart-col:hover .chart-bar { filter: brightness(1.1); transform: scaleX(1.06); }
.chart-day { font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.chart-tooltip {
  position: absolute; bottom: calc(100% + 6px); left: 50%;
  transform: translateX(-50%) translateY(4px);
  opacity: 0; pointer-events: none; z-index: 30;
  padding: 7px 10px; border-radius: 10px; white-space: nowrap;
  background: color-mix(in srgb, var(--fg-surface) 94%, transparent);
  backdrop-filter: blur(10px);
  border: 1px solid var(--fg-border-strong);
  box-shadow: 0 10px 26px rgba(0, 0, 0, 0.18);
  color: var(--fg-text); font-size: var(--fg-fs-xs); line-height: 1.48;
  transition: opacity 150ms ease, transform 150ms cubic-bezier(.22,1,.36,1);
}
.chart-col:hover .chart-tooltip { opacity: 1; transform: translateX(-50%) translateY(0); }
.chart-col:first-child .chart-tooltip { left: 0; transform: translateY(4px); }
.chart-col:first-child:hover .chart-tooltip { transform: translateY(0); }
.chart-col:last-child .chart-tooltip { left: auto; right: 0; transform: translateY(4px); }
.chart-col:last-child:hover .chart-tooltip { transform: translateY(0); }

.model-row { display: grid; gap: 6px; }
.model-row + .model-row { border-top: 1px solid var(--fg-border); padding-top: 10px; }
.bar-track { height: 6px; border-radius: 999px; overflow: hidden; background: var(--fg-surface-2); }
.bar-fill { height: 100%; border-radius: inherit; background: var(--fg-bar-1); transition: width 260ms ease; }

.health-list { display: grid; gap: 7px; font-size: var(--fg-fs-sm); }
.health-row { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.health-key { color: var(--fg-subtle); flex: none; }
.health-val { color: var(--fg-text); text-align: right; overflow-wrap: anywhere; }

.quota-grid { display: grid; gap: 12px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.quota-item {
  display: flex; align-items: center; gap: 13px; padding: 12px 14px;
  border-radius: var(--fg-radius-sm);
  background: var(--fg-surface-soft); border: 1px solid var(--fg-border);
}
.quota-ring { width: 28px; height: 28px; flex: none; }
.quota-body { flex: 1; min-width: 0; display: grid; gap: 6px; }
.quota-top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.quota-name { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); color: var(--fg-muted); }
.quota-rem { font-size: var(--fg-fs-lg); font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.quota-bar { height: 6px; border-radius: 999px; overflow: hidden; background: color-mix(in srgb, var(--fg-muted) 18%, transparent); }
.quota-fill { height: 100%; border-radius: inherit; transition: width 320ms cubic-bezier(.22,1,.36,1); }
.quota-fill.q-ok { background: var(--fg-ok); }
.quota-fill.q-warn { background: var(--fg-warn); }
.quota-fill.q-err { background: var(--fg-err); }
.quota-rem.is-ok { color: var(--fg-ok); }
.quota-rem.is-warn { color: var(--fg-warn); }
.quota-rem.is-err { color: var(--fg-err); }
.quota-foot { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.quota-meta { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; font-size: var(--fg-fs-xs); color: var(--fg-subtle); }

.filters { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.filters input, .filters select {
  min-width: 0; border: 1px solid var(--fg-border); border-radius: 9px;
  padding: 6px 10px; background: var(--fg-bg); color: var(--fg-text); font: inherit; font-size: var(--fg-fs-sm);
}
.filters input { flex: 1 1 180px; }
.filters select { max-width: 190px; }

.history-list, .live-list, .thread-list { display: grid; gap: 8px; }
.model-grid { display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr)); }
.hist-row summary { cursor: pointer; list-style: none; }
.hist-row summary::-webkit-details-marker { display: none; }
.hist-preview { margin-top: 5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.hist-body { display: grid; gap: 9px; margin-top: 10px; border-top: 1px solid var(--fg-border); padding-top: 10px; }
body.is-timeline-view { height: 100vh; height: 100dvh; overflow: hidden; box-sizing: border-box; }
body.is-timeline-view #app,
body.is-timeline-view .dash-wrap { height: 100%; }
body.is-timeline-view .dash { height: 100%; display: flex; flex-direction: column; min-height: 0; }
body.is-timeline-view .dash > header,
body.is-timeline-view #telemetry-error,
body.is-timeline-view #dash-agy-alert-host { flex: none; }
#dash-agy-alert-host:empty { display: none; }
.dash-agy-alert {
  display: flex; align-items: center; justify-content: space-between; gap: 10px 14px; flex-wrap: wrap;
  padding: 9px 13px; border-radius: var(--fg-radius-sm);
  border: 1px solid color-mix(in srgb, var(--fg-warn) 48%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
}
.dash-agy-alert.is-err {
  border-color: color-mix(in srgb, var(--fg-err) 52%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 10%, var(--fg-surface));
}
.dash-agy-alert-main { display: flex; align-items: center; gap: 8px 12px; flex-wrap: wrap; min-width: 0; }
.dash-agy-alert-title {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-warn);
}
.dash-agy-alert.is-err .dash-agy-alert-title { color: var(--fg-err); }
.dash-agy-alert-meta { font-size: var(--fg-fs-xs); color: var(--fg-muted); }
.dash-agy-alert-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-left: auto; }
.dash-agy-alert-actions .btn { height: 26px; padding: 0 10px; font-size: var(--fg-fs-xs); }
.nav-alert-dot {
  width: 7px; height: 7px; border-radius: 999px; flex: none;
  background: var(--fg-warn); box-shadow: 0 0 0 2px color-mix(in srgb, var(--fg-warn) 22%, transparent);
}
.nav-alert-dot.is-err {
  background: var(--fg-err); box-shadow: 0 0 0 2px color-mix(in srgb, var(--fg-err) 22%, transparent);
}
body.is-timeline-view #tab-timeline { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
body.is-timeline-view #tab-timeline > .section-head,
body.is-timeline-view #tab-timeline > .filters,
body.is-timeline-view #history-pager,
body.is-timeline-view #history-empty { flex: none; }
body.is-timeline-view #history-list { flex: 1 1 auto; min-height: 0; align-content: start; overflow: hidden; }
body.is-timeline-view #history-list.has-expanded { overflow-y: auto; }
body.is-timeline-view #history-pager { margin-top: auto; }
.local-model, .thread { display: grid; align-content: start; gap: 6px; }
.local-model h3 { font-size: var(--fg-fs-base); font-weight: var(--fg-w-semibold); }
.notice { color: var(--fg-muted); font-size: var(--fg-fs-sm); padding: 6px 0; }
.error { color: var(--fg-err); font-size: var(--fg-fs-sm); overflow-wrap: anywhere; }
#telemetry-error:empty { display: none; }

@container (max-width: 680px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .bento, .quota-grid { grid-template-columns: 1fr; }
}
@container (max-width: 520px) {
  .hide-narrow { display: none !important; }
  .topbar-inner { padding: 10px 12px; }
  .section { padding: 12px; }
}
.orch-grid { display: grid; gap: 12px; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: stretch; }
.orch-grid > .section { display: flex; flex-direction: column; height: 100%; }
.orch-grid .orch-foot { margin-top: auto; padding-top: 8px; }
.orch-toggle-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; align-items: stretch; }
.orch-toggle-cell {
  display: flex; flex-direction: column; gap: 7px; min-width: 0;
  padding: 10px 11px; border-radius: 10px;
  border: 1px solid var(--fg-border);
  background: color-mix(in srgb, var(--fg-surface-2) 52%, transparent);
  transition: border-color 140ms ease, background 140ms ease;
}
.orch-toggle-cell.is-dirty {
  border-color: color-mix(in srgb, var(--fg-warn) 56%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 6%, var(--fg-surface-2));
}
.orch-toggle-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; min-width: 0; }
.orch-toggle-cell .orch-subhead { margin-top: 0; }
.orch-pending-tag {
  display: inline-flex; align-items: center; gap: 4px; flex: none;
  padding: 1px 6px; border-radius: 999px;
  font-size: 11px; font-weight: var(--fg-w-semibold); line-height: 1.4; white-space: nowrap;
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 14%, var(--fg-surface));
  border: 1px solid color-mix(in srgb, var(--fg-warn) 40%, transparent);
}
.orch-toggle-cell.is-dirty .orch-seg-btn.is-active,
.orch-setting-block.is-dirty .orch-seg-btn.is-active {
  background: color-mix(in srgb, var(--fg-warn) 14%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 52%, transparent);
  color: var(--fg-warn);
  box-shadow: 0 1px 2px color-mix(in srgb, var(--fg-warn) 16%, transparent);
}
.orch-setting-block {
  display: flex; flex-direction: column; gap: 8px; min-width: 0;
  padding: 10px 11px; border-radius: 10px;
  border: 1px solid var(--fg-border);
  background: color-mix(in srgb, var(--fg-surface-2) 45%, transparent);
  transition: border-color 140ms ease, background 140ms ease;
}
.orch-setting-block.is-dirty {
  border-color: color-mix(in srgb, var(--fg-warn) 56%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 6%, var(--fg-surface-2));
}
.orch-setting-block .orch-subhead { margin-top: 0; }
.orch-unsaved-hint {
  margin-right: auto; font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  color: var(--fg-warn); display: inline-flex; align-items: center; gap: 5px;
}
.orch-toggle-cell.is-full { grid-column: 1 / -1; }
.orch-toggle-cell .orch-seg { width: 100%; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.orch-toggle-cell .orch-seg.is-3col { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.orch-toggle-cell .orch-seg-btn { padding: 5px 8px; gap: 4px; font-size: var(--fg-fs-xs); white-space: nowrap; min-width: 0; }
.orch-toggle-cell .orch-seg.is-3col .orch-seg-btn { padding: 6px 6px; white-space: normal; line-height: 1.3; text-align: center; }
.orch-toggle-cell .orch-desc { font-size: var(--fg-fs-xs); line-height: 1.5; }
@container (max-width: 760px) { .orch-grid { grid-template-columns: 1fr; } .orch-grid > .section { height: auto; } }
@container (max-width: 560px) { .orch-toggle-grid { grid-template-columns: 1fr; } }
.acc-sub-tabs {
  display: grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 3px;
  border-radius: 10px; background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.acc-sub-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  border: 1px solid transparent; border-radius: 8px; padding: 7px 14px;
  font-family: var(--fg-sans); font-size: var(--fg-fs-base); font-weight: var(--fg-w-medium);
  background: transparent; color: var(--fg-muted); cursor: pointer; white-space: nowrap;
  transition: background 140ms ease, color 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
}
.acc-sub-btn:hover:not(.is-active) { color: var(--fg-text); background: color-mix(in srgb, var(--fg-surface) 60%, transparent); }
.acc-sub-btn.is-active {
  background: color-mix(in srgb, var(--fg-accent) 13%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 44%, transparent);
  color: var(--fg-accent);
  box-shadow: 0 1px 2px color-mix(in srgb, var(--fg-accent) 14%, transparent);
}
.pager-bar {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
  padding-top: 10px; margin-top: 4px; border-top: 1px solid var(--fg-border);
}
.pager-info { font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.pager-controls { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 4px; }
.pager-btn {
  min-width: 28px; height: 26px; padding: 0 8px; border-radius: 7px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  cursor: pointer; transition: border-color 140ms ease, background 140ms ease, color 140ms ease;
}
.pager-btn:hover:not(:disabled):not(.is-active) { border-color: var(--fg-border-strong); color: var(--fg-text); background: var(--fg-surface-2); }
.pager-btn.is-active {
  border-color: color-mix(in srgb, var(--fg-accent) 48%, transparent);
  background: color-mix(in srgb, var(--fg-accent) 14%, var(--fg-surface));
  color: var(--fg-accent); font-weight: var(--fg-w-semibold);
}
.pager-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.pager-ellipsis { padding: 0 4px; font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.orch-seg {
  display: inline-grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 3px;
  border-radius: 9px; background: var(--fg-surface-2); border: 1px solid var(--fg-border); width: fit-content;
}
.orch-seg-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  border: 1px solid transparent; border-radius: 7px; padding: 5px 14px;
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium);
  background: transparent; color: var(--fg-muted); cursor: pointer;
  transition: background 140ms ease, color 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
}
.orch-seg-btn:hover:not(.is-active) { color: var(--fg-text); background: color-mix(in srgb, var(--fg-surface) 60%, transparent); }
.orch-seg-btn.is-active {
  background: color-mix(in srgb, var(--fg-accent) 13%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 44%, transparent);
  color: var(--fg-accent);
  box-shadow: 0 1px 2px color-mix(in srgb, var(--fg-accent) 14%, transparent);
}
.orch-seg-btn.is-active.is-warn-tone {
  background: color-mix(in srgb, var(--fg-warn) 14%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 48%, transparent);
  color: var(--fg-warn);
  box-shadow: 0 1px 2px color-mix(in srgb, var(--fg-warn) 14%, transparent);
}
.orch-status-bar {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  padding: 8px 10px; border-radius: 9px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
  font-size: var(--fg-fs-sm);
}
.orch-chip {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 2px 8px; border-radius: 999px; font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  background: var(--fg-surface); border: 1px solid var(--fg-border); color: var(--fg-text);
}
.orch-chip.is-on {
  color: var(--fg-ok);
  background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 32%, transparent);
}
.orch-chip.is-off {
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 36%, transparent);
}
.orch-chip-dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; flex: none; }
.orch-desc { font-size: var(--fg-fs-sm); color: var(--fg-subtle); line-height: var(--fg-lh-base); }
.orch-subhead { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-muted); margin-top: 2px; }
.orch-form-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.orch-form-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
@container (max-width: 520px) { .orch-form-2, .orch-form-3 { grid-template-columns: 1fr; } }
.orch-field { display: grid; gap: 5px; min-width: 0; }
.orch-field label { font-size: var(--fg-fs-sm); color: var(--fg-muted); font-weight: var(--fg-w-medium); }
.orch-field-inline { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.orch-field-inline label { flex: 1; min-width: 0; }
.orch-field-inline .orch-input { width: 84px; flex: none; text-align: center; }
.orch-input, .orch-select {
  width: 100%; min-width: 0; box-sizing: border-box;
  height: 32px; padding: 0 10px; border-radius: 8px;
  border: 1px solid var(--fg-border); background: var(--fg-surface); color: var(--fg-text);
  font-size: var(--fg-fs-sm); font-family: inherit;
}
.orch-input:focus, .orch-select:focus { outline: none; border-color: var(--fg-accent); }
.orch-check { display: flex; align-items: center; gap: 8px; font-size: var(--fg-fs-sm); color: var(--fg-text); cursor: pointer; user-select: none; }
.orch-check input { accent-color: var(--fg-accent); margin: 0; }
.orch-credit-row {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;
  padding: 10px 12px; border-radius: 10px; background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.orch-confirm {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
  padding: 10px 12px; border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--fg-warn) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
  font-size: var(--fg-fs-sm); color: var(--fg-text);
}
.orch-foot { display: flex; align-items: center; justify-content: flex-end; gap: 8px; padding-top: 4px; }
.btn.btn-primary { background: var(--fg-accent, #2563eb); color: var(--fg-accent-ink, #ffffff); border-color: transparent; }
.btn.btn-primary:hover { background: color-mix(in srgb, var(--fg-accent, #2563eb) 90%, #000); color: var(--fg-accent-ink, #ffffff); border-color: transparent; }
`;

type Tab = "overview" | "accounts" | "orchestration" | "timeline" | "system";
type TypeFilter = "all" | "task" | "ask" | "failed" | "files";
type ChartMetric = "calls" | "tokens";

const DEFAULT_EFFORTS: string[] = [...DEFAULT_REASONING_EFFORTS];
const REDEEM_KEY_STORAGE = "codex_mcp_pending_redeem_key";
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
  auto_check_update: false,
  sidebar_default_view: "all",
  quota_guard_5h_min_remaining_percent: 5,
  quota_exhausted_behavior: "auto_handback",
  handback_wrapup_owner: "antigravity",
  codex_wrapup_reserve_percent: 3,
  tibo_monitor_enabled: true,
  account_rotation_enabled: true,
  account_proactive_earliest_reset: false,
  codex_accounts: [],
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

function currentDashboardCodexAccountId(): string | null {
  return (
    (typeof quotaData?.account_id === "string" && quotaData.account_id.trim()) ||
    accountPoolData?.active_account_id ||
    null
  );
}

function loadPendingRedeemKey(accountId?: string | null): string | null {
  return loadScopedPendingRedeemKey(accountId ?? currentDashboardCodexAccountId());
}

function savePendingRedeemKey(key: string | null, accountId?: string | null): void {
  pendingRedeemKey = key;
  saveScopedPendingRedeemKey(key, accountId ?? confirmRedeemAccountId ?? currentDashboardCodexAccountId());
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
    auto_check_update: Boolean(src.auto_check_update),
    sidebar_default_view: src.sidebar_default_view === "session" ? "session" : "all",
    quota_guard_5h_min_remaining_percent: Number(src.quota_guard_5h_min_remaining_percent ?? 5),
    quota_exhausted_behavior: normalizeExhaustedBehavior(src.quota_exhausted_behavior),
    handback_wrapup_owner: normalizeWrapupOwner(src.handback_wrapup_owner),
    codex_wrapup_reserve_percent: normalizeWrapupReservePct(src.codex_wrapup_reserve_percent),
    tibo_monitor_enabled: src.tibo_monitor_enabled !== false,
    account_rotation_enabled: src.account_rotation_enabled !== false,
    account_proactive_earliest_reset: Boolean(src.account_proactive_earliest_reset),
    codex_accounts: Array.isArray(src.codex_accounts) ? src.codex_accounts : [],
    orchestration_note: src.orchestration_note ?? "",
    reset_credit_policy: normalizeResetCreditPolicy(src.reset_credit_policy),
    routing_policy: src.routing_policy ?? prefsData?.routing_policy,
    prefs_scope: "global",
    session_key: null,
    has_session_override: false,
    session_override_count: Number(src.session_override_count ?? 0),
  };
}

let activeTab: Tab = "overview";
let accountsSubTab: "agy" | "codex" = "agy";
let historyPageSize = 6;
let historyResizeRaf: number | null = null;
let historyPageCap: { key: string; maxFit: number } | null = null;
const THREAD_PAGE_SIZE = 10;
let historyPage = 1;
let threadPage = 1;
let pruneThreadsInFlight = false;
let chartMetric: ChartMetric = "calls";
const expandedCallIds = new Set<string>();
let searchQuery = "";
let modelFilter = "";
let typeFilter: TypeFilter = "all";
let autoRefresh = true;
let clearInFlight = false;
let resetInFlight = false;
const cancellingJobIds = new Set<string>();
let dashTelemetryPollTimer: number | null = null;
let dashTornDown = false;
let overviewSessionFilter = "";
let snapshot: TelemetrySnapshot | null = null;
let healthData: HealthPayload | null = null;
let quotaData: QuotaPayload | null = null;
let modelsData: ModelListPayload | null = null;
let threadsData: ThreadListPayload | null = null;
let systemLoaded = false;
let prefsData: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let domainProfiles: DomainProfilePayload[] = [];
let customProfileEditorOpen = false;
let customProfileJsonDraft = JSON.stringify(
  {
    id: "custom_domain",
    name: "Custom Domain",
    name_zh: "自定义专业画像",
    description: "Tailored dual-model collaboration profile.",
    default_pattern: "spec_split_parallel",
    risk_floor: "low",
    match_signals: { keywords: ["custom"], file_patterns: [] },
    capability_split: {
      antigravity_owns: ["discovery_and_synthesis", "human_decision_gates"],
      codex_owns: ["deep_logic", "adversarial_verification"],
    },
    verification: {
      mode: "artifact_rubric",
      reviewer_role: "skeptic",
      blocker_rubric: ["Fails explicit acceptance criteria"],
    },
  },
  null,
  2,
);
let draftPrefs: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let confirmResetOpen = false;
let confirmRedeemAccountId: string | null = null;
let redeemingCredit = false;
let lastRedeemError: string | null = null;
let selectedCreditId = "";
let tiboData: TiboMonitorPayload | null = null;
let tiboChecking = false;
let tiboPendingRefresh = false;
let tiboPendingForce = false;
let accountPoolData: AccountPoolPayload | null = null;
let accountPoolReqSeq = 0;
let quotaReqSeq = 0;
let accountPoolError: string | null = null;
let accountPoolLoading = false;
let accountBusy = false;
let loginPollTimer: number | null = null;
let lastNotifiedLoginTs: number | null = null;
let pendingRedeemKey: string | null = null;
let warmupDraft: DailyWarmupConfig | null = null;
let warmupSaving = false;
let warmupRunning = false;
let codexAutoDetailsOpen = false;
let codexWarmupDetailsOpen = false;
let dAutoCreditDetailsOpen = false;
let dTiboDetailsOpen = false;
let updateStatus: UpdateStatusPayload | null = null;
let checkingUpdate = false;
let applyingUpdate = false;
let confirmUpdateOpen = false;
let autoUpdateCheckedOnce = false;
let prefsReqSeq = 0;
let prefsLoading = false;
let prefsLoaded = false;
let prefsLoadFailed = false;

const domSig = new Map<string, string>();
const activeClocks = new Map<string, number>();
let orbInstance = null as ParticleOrb | null;
let activeOrbPhase: OrbState = "idle";

const app = new App({ name: "AGY-Codex Hub", version: APP_VERSION }, {});
installInFlightToolQueue(app, 3);
const agyCtrl = new AgyAccountsController({
  app,
  surface: "dashboard",
  isVisible: () => activeTab === "accounts" && accountsSubTab === "agy",
  isCodexEnabled: () => prefsLoaded && !prefsLoadFailed && prefsData.codex_enabled !== false,
  onStateChange: () => {
    renderDashboardAgyAlert();
  },
});
const style = document.createElement("style");
style.textContent = DASHBOARD_CSS;
document.head.append(style);
const root = document.getElementById("app") as HTMLDivElement;

function setHtmlIfChanged(id: string, sig: string, html: string): void {
  if (domSig.get(id) === sig) return;
  const el = document.getElementById(id);
  if (!el) return;
  el.innerHTML = html;
  domSig.set(id, sig);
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

function mountOrb(): void {
  orbInstance?.destroy();
  orbInstance = null;
  const canvas = document.getElementById("codex-orb") as HTMLCanvasElement | null;
  if (canvas) {
    try {
      orbInstance = new ParticleOrb(canvas, 40, 26);
    } catch {
      orbInstance = null;
    }
  }
}

function renderQuotaSkeleton(): string {
  return `<section class="fg-shell section">
    <div class="section-head">
      <span class="section-title">${ICONS.gauge}<h2>${escapeHtml(t("quotaTitle"))}</h2></span>
      <div class="skeleton" style="height:22px;width:132px;border-radius:999px;"></div>
    </div>
    <div class="quota-grid">
      ${[0, 1]
        .map(
          () => `<div class="quota-item">
        <div class="skeleton" style="width:28px;height:28px;border-radius:50%;flex:none;"></div>
        <div class="quota-body">
          <div style="display:flex;justify-content:space-between;gap:8px;">
            <div class="skeleton" style="height:12px;width:72px;"></div>
            <div class="skeleton" style="height:15px;width:64px;"></div>
          </div>
          <div class="skeleton" style="height:6px;width:100%;border-radius:999px;"></div>
          <div style="display:flex;justify-content:space-between;gap:8px;">
            <div class="skeleton" style="height:11px;width:48px;"></div>
            <div class="skeleton" style="height:11px;width:78px;"></div>
          </div>
        </div>
      </div>`,
        )
        .join("")}
    </div>
  </section>`;
}

function renderSkeletonKpis(): string {
  return `<div class="kpi-grid">${Array.from(
    { length: 4 },
    () => `<div class="fg-shell kpi-card">
      <div class="skeleton" style="height:12px;width:58%;"></div>
      <div class="skeleton" style="height:24px;width:72%;margin-top:4px;"></div>
      <div class="skeleton" style="height:11px;width:48%;margin-top:4px;"></div>
    </div>`,
  ).join("")}</div>`;
}

function renderShell(): void {
  domSig.clear();
  const tabs: [Tab, string, string][] = [
    ["overview", t("tabOverview"), ICONS.overview],
    ["accounts", t("tabAccounts"), ICONS.spark],
    ["orchestration", t("tabOrchestration"), ICONS.layers],
    ["timeline", t("tabTimeline"), ICONS.history],
    ["system", t("tabSystem"), ICONS.sliders],
  ];
  const filters: [TypeFilter, string][] = [
    ["all", t("filterAll")],
    ["task", t("filterTask")],
    ["ask", t("filterAsk")],
    ["failed", t("filterFailed")],
    ["files", t("filterFiles")],
  ];

  root.innerHTML = `
    <div class="dash-wrap">
      <main class="dash">
        <header class="fg-shell" style="overflow:hidden;">
          <div class="topbar-inner">
            <div class="controls brand">
              ${CODEX_MARK_SVG}
              <h1>${escapeHtml(t("monitorTitle"))}</h1>
              <span id="top-status"></span>
              <span class="pill pill-official hide-narrow" title="${escapeHtml(t("officialBadgeTitle"))}">
                ${SHIELD_SVG} ${escapeHtml(t("officialBadge"))}
              </span>
            </div>
            <div class="controls">
              ${renderGithubButton()}
              ${renderLangButton()}
              <button type="button" class="btn" id="auto" aria-pressed="${autoRefresh}">${escapeHtml(autoRefresh ? t("autoOn") : t("autoOff"))}</button>
              <button type="button" class="btn" id="refresh">${ICONS.refresh}<span>${escapeHtml(t("refresh"))}</span></button>
              <button type="button" class="btn btn-danger hide-narrow" id="clear" ${clearInFlight ? "disabled" : ""}>${ICONS.trash}<span>${escapeHtml(t("clearHistory"))}</span></button>
            </div>
          </div>
          <div class="topbar-tabs">
            <div class="nav-tabs" role="tablist" aria-label="${escapeHtml(t("monitorTitle"))}">
              ${tabs
                .map(
                  ([id, label, icon]) => `<button type="button" class="nav-tab" role="tab" data-tab="${id}"
                aria-selected="${id === activeTab}">${icon}<span>${escapeHtml(label)}</span>${id === "accounts" ? `<span id="nav-accounts-alert"></span>` : ""}${id === "system" && updateStatus?.has_update ? `<span class="pill pill-accent" style="padding:1px 6px;font-size:var(--fg-fs-xs);">${escapeHtml(t("updBadgeNew"))}</span>` : ""}</button>`,
                )
                .join("")}
            </div>
          </div>
          <div class="top-loader" id="top-loader" aria-hidden="true"></div>
        </header>

        <div class="error" id="telemetry-error" role="status"></div>
        <div id="dash-agy-alert-host"></div>

        <div class="dashboard-tab" id="tab-overview" ${activeTab !== "overview" ? "hidden" : ""}>
          <section class="fg-shell orb-hero" id="orb-hero">
            <div class="orb-scope-bar" id="orb-scope-bar"></div>
            <div class="orb-hero-top">
              <div class="orb-canvas-wrap"><canvas id="codex-orb" aria-hidden="true"></canvas></div>
              <div class="orb-head-info">
                <div class="orb-title-row">
                  <span class="orb-title-left">
                    <span class="orb-title" id="orb-title">${escapeHtml(t("orbIdle"))}</span>
                    <span class="phase-chip" id="orb-phase-chip"></span>
                  </span>
                  <span class="orb-title-right">
                    <span class="orb-pct mono tabular" id="orb-pct"></span>
                    <span id="orb-hero-actions"></span>
                  </span>
                </div>
                <div class="orb-sub" id="orb-sub">${escapeHtml(t("orbIdleSub"))}</div>
              </div>
            </div>
            <div id="orb-progress"></div>
            <div id="orb-steps"></div>
            <div class="orb-hero-foot mono tabular" id="orb-foot"></div>
          </section>
          <div id="live-overview"></div>
          <div id="overview-quota">${quotaData ? renderQuotaCard() : renderQuotaSkeleton()}</div>
          <div id="overview-kpis">${renderSkeletonKpis()}</div>
          <div class="bento">
            <div class="bento-col">
              <div id="overview-chart"></div>
            </div>
            <div class="bento-col">
              <div id="overview-models"></div>
              <div id="overview-health"></div>
            </div>
          </div>
        </div>

        <div class="dashboard-tab" id="tab-accounts" ${activeTab !== "accounts" ? "hidden" : ""}>
          <div class="acc-sub-tabs" role="tablist" aria-label="${escapeHtml(t("tabAccounts"))}">
            <button type="button" class="acc-sub-btn ${accountsSubTab === "agy" ? "is-active" : ""}" role="tab" aria-selected="${accountsSubTab === "agy"}" data-accounts-subtab="agy">${escapeHtml(t("agyTitle"))}</button>
            <button type="button" class="acc-sub-btn ${accountsSubTab === "codex" ? "is-active" : ""}" role="tab" aria-selected="${accountsSubTab === "codex"}" data-accounts-subtab="codex">${escapeHtml(t("codexAccountsTitle"))}</button>
          </div>
          <section class="fg-shell section" id="dash-agy-section" ${accountsSubTab !== "agy" ? "hidden" : ""}>
            <div id="dash-agy-host"></div>
          </section>
          <section class="fg-shell section" id="dash-codex-accounts-section" ${accountsSubTab !== "codex" ? "hidden" : ""}>
            <div id="dash-codex-accounts-host"></div>
          </section>
        </div>

        <div class="dashboard-tab" id="tab-orchestration" ${activeTab !== "orchestration" ? "hidden" : ""}></div>

        <section class="dashboard-tab fg-shell section" id="tab-timeline" ${activeTab !== "timeline" ? "hidden" : ""}>
          <div class="section-head">
            <span class="section-title">${ICONS.history}<h2>${escapeHtml(t("timelineTitle"))}</h2></span>
            <div class="controls">
              <span class="mono tabular muted" id="history-count"></span>
              <button type="button" class="btn btn-subtle" id="export-json">${ICONS.download}<span>${escapeHtml(t("exportJson"))}</span></button>
            </div>
          </div>
          <div class="filters">
            <input type="search" id="history-search" value="${escapeHtml(searchQuery)}" placeholder="${escapeHtml(t("searchPlaceholder"))}">
            <select id="history-model"><option value="">${escapeHtml(t("allModels"))}</option></select>
            <div class="controls">
              ${filters
                .map(
                  ([id, label]) => `<button type="button" class="btn" data-filter="${id}" aria-pressed="${id === typeFilter}">${escapeHtml(label)}</button>`,
                )
                .join("")}
            </div>
          </div>
          <div id="history-list" class="history-list"></div>
          <div id="history-pager"></div>
          <p id="history-empty" class="notice" hidden>${escapeHtml(t("timelineEmpty"))}</p>
        </section>

        <div class="dashboard-tab" id="tab-system" ${activeTab !== "system" ? "hidden" : ""}>
          <section class="fg-shell section">
            <div class="section-head">
              <span class="section-title">${ICONS.download}<h2>${escapeHtml(t("updTitle"))}</h2></span>
              <div class="controls">
                <button type="button" class="btn" id="check-update-btn" ${checkingUpdate || applyingUpdate ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(checkingUpdate ? t("updChecking") : t("updCheckBtn"))}</span></button>
              </div>
            </div>
            <div id="system-update"></div>
          </section>
          <section class="fg-shell section">
            <div class="section-head">
              <span class="section-title">${SHIELD_SVG}<h2>${escapeHtml(t("healthTitle"))}</h2></span>
              <button type="button" class="btn" id="refresh-health">${ICONS.refresh}<span>${escapeHtml(t("healthRefresh"))}</span></button>
            </div>
            <div id="system-health"></div>
          </section>
          <section class="fg-shell section">
            <span class="section-title">${ICONS.layers}<h2>${escapeHtml(t("localModelsTitle"))}</h2></span>
            <div id="local-models"></div>
          </section>
          <section class="fg-shell section">
            <div class="section-head" style="flex-wrap:wrap;gap:8px;">
              <span class="section-title">${ICONS.terminal}<h2>${escapeHtml(t("threadsTitle"))}</h2></span>
              <div class="controls">
                <span id="thread-prune-actions"></span>
                <button type="button" class="btn btn-danger" id="reset" ${resetInFlight ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("resetServer"))}</span></button>
              </div>
            </div>
            <div id="thread-prune-note"></div>
            <div id="thread-list" class="thread-list"></div>
            <div id="thread-pager"></div>
          </section>
        </div>
      </main>
    </div>`;

  mountOrb();
  bindInputEvents();
  document.body.classList.toggle("is-timeline-view", activeTab === "timeline");
  agyCtrl.mount(activeTab === "accounts" && accountsSubTab === "agy" ? document.getElementById("dash-agy-host") : null);
  renderDashboardAgyAlert();
  renderAllData();
  if (activeTab === "timeline") scheduleHistoryPageSync();
}

function getMatchedFreshDashboardCodexAlert(): {
  severity: "warn" | "err";
  paused: boolean;
  h5: number | null;
  w7: number | null;
} | null {
  if (prefsData.codex_enabled === false) return null;
  const activeAcc = accountPoolData?.accounts?.find((a) => a.is_active) || null;
  const liveQ = quotaData?.available ? quotaData : null;
  const liveAccId = typeof liveQ?.account_id === "string" && liveQ.account_id.trim() ? liveQ.account_id.trim() : null;
  const matchedQ = liveQ && (!activeAcc || (liveAccId && liveAccId === activeAcc.id)) ? liveQ : null;
  const nowSec = Date.now() / 1000;
  const isStale = (resetsAt: number | null | undefined, fetchedAt: number | null | undefined): boolean => {
    if (typeof resetsAt !== "number" || !Number.isFinite(resetsAt) || resetsAt <= 0 || resetsAt > nowSec) return false;
    return typeof fetchedAt !== "number" || !Number.isFinite(fetchedAt) || fetchedAt < resetsAt;
  };
  const fetchedAt = matchedQ?.fetched_at ?? activeAcc?.last_checked_at ?? null;
  const p5h = matchedQ?.primary ? matchedQ.primary.remaining_percent : (activeAcc?.primary_remaining_percent ?? null);
  const p7d = matchedQ?.secondary ? matchedQ.secondary.remaining_percent : (activeAcc?.secondary_remaining_percent ?? null);
  const p5hReset = matchedQ?.primary?.resets_at ?? activeAcc?.resets_at ?? null;
  const p7dReset = matchedQ?.secondary?.resets_at ?? activeAcc?.secondary_resets_at ?? null;
  const g = matchedQ?.quota_guard;
  if (g?.active && g.paused && !isStale(g.resets_at, matchedQ?.fetched_at)) {
    return {
      severity: "err",
      paused: true,
      h5: typeof p5h === "number" ? p5h : (g.primary_remaining_percent ?? null),
      w7: typeof p7d === "number" ? p7d : null,
    };
  }
  const low5hFresh = typeof p5h === "number" && p5h <= 15 && !isStale(p5hReset, fetchedAt);
  const low7dFresh = typeof p7d === "number" && p7d <= 15 && !isStale(p7dReset, fetchedAt);
  if (!low5hFresh && !low7dFresh) return null;
  const exhausted = (low5hFresh && p5h <= 0) || (low7dFresh && p7d <= 0);
  return {
    severity: exhausted ? "err" : "warn",
    paused: false,
    h5: typeof p5h === "number" ? p5h : null,
    w7: typeof p7d === "number" ? p7d : null,
  };
}

function renderDashboardAgyAlert(): void {
  const host = document.getElementById("dash-agy-alert-host");
  const navDot = document.getElementById("nav-accounts-alert");
  const onAgyView = activeTab === "accounts" && accountsSubTab === "agy";
  const onCodexAccountsView = activeTab === "accounts" && accountsSubTab === "codex";
  const agyAlert = agyCtrl.getCollapsedAlert();
  const codexAlert = getMatchedFreshDashboardCodexAlert();
  const showAgyBanner = Boolean(agyAlert && !onAgyView);
  const showCodexBanner = Boolean(codexAlert && !onCodexAccountsView && activeTab !== "orchestration");
  if (navDot) {
    const showDot = showAgyBanner || (Boolean(codexAlert) && !onCodexAccountsView);
    const isErrDot = (showAgyBanner && agyAlert?.severity === "err") || (Boolean(codexAlert) && !onCodexAccountsView && codexAlert?.severity === "err");
    const dotTitle = showAgyBanner
      ? agyAlert?.severity === "err"
        ? t("agyCollapsedExhaustedTitle")
        : t("agyCollapsedLowTitle")
      : codexAlert?.paused
        ? t("codexCollapsedPausedTitle")
        : codexAlert?.severity === "err"
          ? t("codexCollapsedExhaustedTitle")
          : t("codexCollapsedLowTitle");
    navDot.innerHTML = showDot
      ? `<span class="nav-alert-dot ${isErrDot ? "is-err" : ""}" title="${escapeHtml(dotTitle)}"></span>`
      : "";
  }
  if (!host) return;
  const parts: string[] = [];
  if (showAgyBanner && agyAlert) {
    const isErr = agyAlert.severity === "err";
    const title = isErr ? t("agyCollapsedExhaustedTitle") : t("agyCollapsedLowTitle");
    const metrics = t("agyCollapsedMetrics", {
      h5: agyAlert.h5 === null ? "—" : `${agyAlert.h5}%`,
      w7: agyAlert.w7 === null ? "—" : `${agyAlert.w7}%`,
    });
    parts.push(`<div class="dash-agy-alert ${isErr ? "is-err" : ""}" role="status">
      <div class="dash-agy-alert-main">
        <span class="dash-agy-alert-title">${ICONS.bolt}<span>${escapeHtml(title)}</span></span>
        <span class="dash-agy-alert-meta mono tabular">${escapeHtml(metrics)}</span>
      </div>
      <div class="dash-agy-alert-actions">
        <button type="button" class="btn btn-subtle" id="dash-agy-alert-open">${escapeHtml(t("agyHubOpenAccountsBtn"))}</button>
      </div>
    </div>`);
  }
  if (showCodexBanner && codexAlert) {
    const isErr = codexAlert.severity === "err";
    const title = codexAlert.paused
      ? t("codexCollapsedPausedTitle")
      : isErr
        ? t("codexCollapsedExhaustedTitle")
        : t("codexCollapsedLowTitle");
    const metrics = t("agyCollapsedMetrics", {
      h5: codexAlert.h5 === null ? "—" : `${codexAlert.h5}%`,
      w7: codexAlert.w7 === null ? "—" : `${codexAlert.w7}%`,
    });
    parts.push(`<div class="dash-agy-alert ${isErr ? "is-err" : ""}" role="status">
      <div class="dash-agy-alert-main">
        <span class="dash-agy-alert-title">${ICONS.gauge}<span>${escapeHtml(title)}</span></span>
        <span class="dash-agy-alert-meta mono tabular">${escapeHtml(metrics)}</span>
      </div>
      <div class="dash-agy-alert-actions">
        <button type="button" class="btn btn-subtle" id="dash-codex-alert-open">${escapeHtml(t("codexHubOpenAccountsBtn"))}</button>
      </div>
    </div>`);
  }
  const nextHtml = parts.join("");
  if (host.innerHTML !== nextHtml) {
    host.innerHTML = nextHtml;
    if (activeTab === "timeline") scheduleHistoryPageSync();
  }
}

function miniRingSvg(remainingPct: number, toneColor: string): string {
  const r = 11;
  const c = 2 * Math.PI * r;
  const clamped = Math.max(0, Math.min(100, remainingPct));
  const offset = c * (1 - clamped / 100);
  return `<svg class="quota-ring" viewBox="0 0 28 28" aria-hidden="true">
    <circle cx="14" cy="14" r="${r}" fill="none" stroke="var(--fg-border-strong)" stroke-width="2.5" opacity="0.45"/>
    <circle cx="14" cy="14" r="${r}" fill="none" stroke="${toneColor}" stroke-width="2.5"
      stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"
      transform="rotate(-90 14 14)" style="transition:stroke-dashoffset 360ms cubic-bezier(.22,1,.36,1);"/>
  </svg>`;
}

function formatResetLabel(resetsAt?: number | null, isWeekly = false): string {
  if (!resetsAt) return "";
  const nowSec = Math.floor(Date.now() / 1000);
  const rawDiffSec = resetsAt - nowSec;
  if (rawDiffSec <= 0) {
    return t("agyResetPassed");
  }
  if (!isWeekly && rawDiffSec < 24 * 3600) {
    const h = Math.floor(rawDiffSec / 3600);
    const m = Math.floor((rawDiffSec % 3600) / 60);
    const span = h > 0 ? `${h}h ${m}m` : `${Math.max(1, m)}m`;
    return t("quotaResetIn", { time: span });
  }
  const d = new Date(resetsAt * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return t("quotaResetAt", { time: stamp });
}

function quotaCardRenderKey(): string {
  return `${JSON.stringify(quotaData)}|${Math.floor(Date.now() / 30000)}`;
}

function renderQuotaWindow(label: string, win: QuotaWindow | null | undefined, isWeekly: boolean): string {
  if (!win) return "";
  const raw = clampQuotaRaw(win.remaining_percent) ?? 0;
  const remTone = raw <= 0 ? "is-err" : raw <= 15 ? "is-warn" : "is-ok";
  const ringColor = raw <= 0 ? "var(--fg-err)" : "var(--fg-ok)";
  const resetText = formatResetLabel(win.resets_at, isWeekly);
  return `
    <div class="quota-item">
      ${miniRingSvg(raw, ringColor)}
      <div class="quota-body">
        <div class="quota-top">
          <span class="quota-name">${escapeHtml(label)}</span>
          <span class="quota-rem ${remTone} mono tabular">${escapeHtml(t("quotaRemaining", { pct: formatQuotaPct(raw) }))}</span>
        </div>
        <div class="quota-bar"><div class="quota-fill q-ok" style="width:${raw}%"></div></div>
        <div class="quota-foot mono tabular">
          <span>${escapeHtml(resetText)}</span>
        </div>
      </div>
    </div>`;
}

function renderQuotaCard(): string {
  const q = quotaData;
  if (!q) return renderQuotaSkeleton();
  if (q.mode === "api_key") {
    return `<section class="fg-shell section">
      <div class="section-head"><span class="section-title">${ICONS.gauge}<h2>${escapeHtml(t("quotaTitle"))}</h2></span><span class="pill">API Key</span></div>
      <p class="notice">${escapeHtml(t("quotaApiKey"))}</p>
    </section>`;
  }
  if (!q.available) {
    return `<section class="fg-shell section">
      <div class="section-head">
        <span class="section-title">${ICONS.gauge}<h2>${escapeHtml(t("quotaTitle"))}</h2></span>
        <button type="button" class="btn btn-subtle" id="refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("quotaRefresh"))}</span></button>
      </div>
      <p class="notice">${escapeHtml(t("quotaUnavailable"))}</p>
    </section>`;
  }
  const plan = (q.plan_type || "ChatGPT").toUpperCase();
  const credits = q.reset_credits_available ? t("quotaCredits", { n: q.reset_credits_available }) : "";
  return `
    <section class="fg-shell section">
      <div class="section-head">
        <span class="section-title">${ICONS.gauge}<h2>${escapeHtml(t("quotaTitle"))}</h2></span>
        <div class="controls">
          <span class="pill pill-official">${SHIELD_SVG} ${escapeHtml(t("quotaSource", { plan }))}</span>
          <button type="button" class="btn btn-subtle" id="refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("quotaRefresh"))}</span></button>
        </div>
      </div>
      <div class="quota-grid">
        ${renderQuotaWindow(formatQuotaWindowTitle(q.primary?.window_minutes, t("quota5h")), q.primary, false)}
        ${renderQuotaWindow(formatQuotaWindowTitle(q.secondary?.window_minutes, t("quotaWeekly")), q.secondary, true)}
      </div>
      ${credits ? `<div class="quota-meta"><span>${escapeHtml(credits)}</span><button type="button" class="btn btn-subtle" data-tab="orchestration">${escapeHtml(t("tabOrchestration"))} →</button></div>` : ""}
    </section>`;
}

function getOrchModelOptions(): { id: string; label: string }[] {
  const seen = new Set<string>();
  const opts: { id: string; label: string }[] = [];
  for (const m of modelsData?.models || []) {
    seen.add(m.id);
    const tag = m.id.toLowerCase().includes("astra") ? ` (${t("sbHighCostTag")})` : "";
    opts.push({ id: m.id, label: `${m.id}${tag}` });
  }
  for (const fb of [prefsData.auto_primary_model, prefsData.auto_review_model, prefsData.manual_model, "gpt-6.2-sol", "gpt-6.2-astra"]) {
    if (fb && !seen.has(fb)) {
      seen.add(fb);
      const tag = fb.toLowerCase().includes("astra") ? ` (${t("sbHighCostTag")})` : "";
      opts.push({ id: fb, label: `${fb}${tag}` });
    }
  }
  return opts;
}

function getOrchSupportedEfforts(modelId?: string | null): string[] {
  const found = modelsData?.models?.find((m) => m.id === modelId);
  return found?.supported_reasoning_efforts?.length ? found.supported_reasoning_efforts : DEFAULT_EFFORTS;
}

function syncOrchDraftFromDom(): void {
  const host = document.getElementById("tab-orchestration");
  if (!host || host.hidden) return;
  const profSel = document.getElementById("d-default-profile") as HTMLSelectElement | null;
  if (profSel) draftPrefs.default_profile = normalizeDefaultProfile(profSel.value);
  const elChk = document.getElementById("d-elastic-enabled") as HTMLInputElement | null;
  if (elChk) draftPrefs.quota_elasticity = { ...normalizeQuotaElasticity(draftPrefs.quota_elasticity), enabled: elChk.checked };
  const profJsonEl = document.getElementById("d-custom-profile-json") as HTMLTextAreaElement | null;
  if (profJsonEl) customProfileJsonDraft = profJsonEl.value;
  if (draftPrefs.mode === "manual") {
    const m = (document.getElementById("d-manual-model") as HTMLSelectElement | null)?.value;
    const e = (document.getElementById("d-manual-effort") as HTMLSelectElement | null)?.value;
    if (m) draftPrefs.manual_model = m;
    if (e) draftPrefs.manual_reasoning_effort = e;
  } else {
    const p = (document.getElementById("d-auto-primary") as HTMLSelectElement | null)?.value;
    const r = (document.getElementById("d-auto-review") as HTMLSelectElement | null)?.value;
    const pl = (document.getElementById("d-stage-plan") as HTMLSelectElement | null)?.value;
    const ex = (document.getElementById("d-stage-execute") as HTMLSelectElement | null)?.value;
    const rv = (document.getElementById("d-stage-review") as HTMLSelectElement | null)?.value;
    const bh = (document.getElementById("d-block-high-cost") as HTMLInputElement | null)?.checked;
    const nt = (document.getElementById("d-orch-note") as HTMLInputElement | null)?.value;
    if (p) draftPrefs.auto_primary_model = p;
    if (r !== undefined) draftPrefs.auto_review_model = r;
    if (pl) draftPrefs.auto_effort_by_stage.plan = pl;
    if (ex) draftPrefs.auto_effort_by_stage.execute = ex;
    if (rv) draftPrefs.auto_effort_by_stage.review = rv;
    if (bh !== undefined) draftPrefs.block_high_cost_models = bh;
    if (nt !== undefined) draftPrefs.orchestration_note = nt;
  }
  const wr = (document.getElementById("d-wrapup-reserve") as HTMLInputElement | null)?.value;
  if (wr !== undefined && wr !== "" && Number.isFinite(Number(wr))) {
    draftPrefs.codex_wrapup_reserve_percent = normalizeWrapupReservePct(wr);
  }
  const chk = document.getElementById("d-auto-credit-chk") as HTMLInputElement | null;
  if (chk) draftPrefs.reset_credit_policy.allow_model_auto_use = chk.checked;
  const vr = (document.getElementById("d-cond-reserve") as HTMLInputElement | null)?.value;
  if (vr !== undefined && vr !== "" && Number.isFinite(Number(vr))) draftPrefs.reset_credit_policy.min_reset_credits_reserve = Number(vr);
  const tiboChk = document.getElementById("d-tibo-enable-chk") as HTMLInputElement | null;
  if (tiboChk) draftPrefs.tibo_monitor_enabled = tiboChk.checked;
  const cardSel = document.getElementById("d-credit-select") as HTMLSelectElement | null;
  if (cardSel) selectedCreditId = cardSel.value;
  syncResetScenariosFromDom(draftPrefs.reset_credit_policy.scenarios, "d");
}

function renderDashboardCodexAccounts(): void {
  const host = document.getElementById("dash-codex-accounts-host");
  if (!host) return;
  host.innerHTML = renderAccountPoolPanel(accountPoolData, prefsData.account_rotation_enabled !== false, accountBusy, "d", {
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
  });
}

function isOrchLeftDirty(): boolean {
  if (!prefsLoaded) return false;
  if ((draftPrefs.codex_enabled !== false) !== (prefsData.codex_enabled !== false)) return true;
  if ((draftPrefs.sidebar_default_view === "session") !== (prefsData.sidebar_default_view === "session")) return true;
  if (normalizeDefaultProfile(draftPrefs.default_profile) !== normalizeDefaultProfile(prefsData.default_profile)) return true;
  if (normalizeExecutionBias(draftPrefs.execution_bias) !== normalizeExecutionBias(prefsData.execution_bias)) return true;
  if (normalizeAutonomyLevel(draftPrefs.default_autonomy) !== normalizeAutonomyLevel(prefsData.default_autonomy)) return true;
  const draftEl = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
  const savedEl = normalizeQuotaElasticity(prefsData.quota_elasticity);
  if (draftEl.enabled !== savedEl.enabled || draftEl.mode !== savedEl.mode) return true;
  if ((draftPrefs.quota_exhausted_behavior || "auto_handback") !== (prefsData.quota_exhausted_behavior || "auto_handback")) return true;
  const draftWrapupOwner = normalizeWrapupOwner(draftPrefs.handback_wrapup_owner);
  const savedWrapupOwner = normalizeWrapupOwner(prefsData.handback_wrapup_owner);
  if (draftWrapupOwner !== savedWrapupOwner) return true;
  if (
    draftWrapupOwner === "codex" &&
    normalizeWrapupReservePct(draftPrefs.codex_wrapup_reserve_percent) !==
      normalizeWrapupReservePct(prefsData.codex_wrapup_reserve_percent)
  ) {
    return true;
  }
  if (draftPrefs.mode !== prefsData.mode) return true;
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

function isOrchRightDirty(): boolean {
  if (!prefsLoaded) return false;
  return (
    (draftPrefs.tibo_monitor_enabled !== false) !== (prefsData.tibo_monitor_enabled !== false) ||
    JSON.stringify(draftPrefs.reset_credit_policy) !== JSON.stringify(prefsData.reset_credit_policy)
  );
}

function renderOrchestration(): void {
  const host = document.getElementById("tab-orchestration");
  if (!host) return;
  const opts = getOrchModelOptions();
  const renderModelOpts = (selected: string, allowFollow = false): string => {
    const out: string[] = [];
    if (allowFollow) out.push(`<option value="" ${!selected ? "selected" : ""}>${escapeHtml(t("sbFollowPrimary"))}</option>`);
    for (const o of opts) out.push(`<option value="${escapeHtml(o.id)}" ${o.id === selected ? "selected" : ""}>${escapeHtml(o.label)}</option>`);
    return out.join("");
  };
  const renderEffortOpts = (efforts: string[], selected: string): string =>
    efforts.map((e) => `<option value="${escapeHtml(e)}" ${e === selected ? "selected" : ""}>${escapeHtml(e)}</option>`).join("");

  const isManual = draftPrefs.mode === "manual";
  const manualEfforts = getOrchSupportedEfforts(draftPrefs.manual_model);
  const autoEfforts = getOrchSupportedEfforts(draftPrefs.auto_primary_model);
  const reviewEfforts = getOrchSupportedEfforts(draftPrefs.auto_review_model || draftPrefs.auto_primary_model);
  const credits = quotaData?.reset_credits_available ?? 0;
  const pol = draftPrefs.reset_credit_policy;

  const modelFields = isManual
    ? `
      <p class="orch-desc">${escapeHtml(t("sbModeManualDesc"))}</p>
      <div class="orch-form-2">
        <div class="orch-field">
          <label for="d-manual-model">${escapeHtml(t("sbFieldManualModel"))}</label>
          <select id="d-manual-model" class="orch-select mono">${renderModelOpts(draftPrefs.manual_model || "gpt-6.2-sol")}</select>
        </div>
        <div class="orch-field">
          <label for="d-manual-effort">${escapeHtml(t("sbFieldManualEffort"))}</label>
          <select id="d-manual-effort" class="orch-select mono">${renderEffortOpts(manualEfforts, draftPrefs.manual_reasoning_effort || "medium")}</select>
        </div>
      </div>`
    : `
      <p class="orch-desc">${escapeHtml(t("sbModeAutoDesc"))}</p>
      <div class="orch-form-2">
        <div class="orch-field">
          <label for="d-auto-primary">${escapeHtml(t("sbFieldAutoPrimary"))}</label>
          <select id="d-auto-primary" class="orch-select mono">${renderModelOpts(draftPrefs.auto_primary_model)}</select>
        </div>
        <div class="orch-field">
          <label for="d-auto-review">${escapeHtml(t("sbFieldAutoReview"))}</label>
          <select id="d-auto-review" class="orch-select mono">${renderModelOpts(draftPrefs.auto_review_model, true)}</select>
        </div>
      </div>
      <div class="orch-subhead">${escapeHtml(t("sbSectionStageEfforts"))}</div>
      <div class="orch-form-3">
        <div class="orch-field">
          <label for="d-stage-plan">${escapeHtml(t("sbFieldStagePlan"))}</label>
          <select id="d-stage-plan" class="orch-select mono">${renderEffortOpts(autoEfforts, draftPrefs.auto_effort_by_stage.plan)}</select>
        </div>
        <div class="orch-field">
          <label for="d-stage-execute">${escapeHtml(t("sbFieldStageExecute"))}</label>
          <select id="d-stage-execute" class="orch-select mono">${renderEffortOpts(autoEfforts, draftPrefs.auto_effort_by_stage.execute)}</select>
        </div>
        <div class="orch-field">
          <label for="d-stage-review">${escapeHtml(t("sbFieldStageReview"))}</label>
          <select id="d-stage-review" class="orch-select mono">${renderEffortOpts(reviewEfforts, draftPrefs.auto_effort_by_stage.review)}</select>
        </div>
      </div>
      <label class="orch-check">
        <input type="checkbox" id="d-block-high-cost" ${draftPrefs.block_high_cost_models ? "checked" : ""} />
        <span>${escapeHtml(t("sbFieldBlockHighCost"))}</span>
      </label>
      <div class="orch-field">
        <label for="d-orch-note">${escapeHtml(t("sbFieldOrchNote"))}</label>
        <input id="d-orch-note" class="orch-input" type="text" maxlength="200" placeholder="${escapeHtml(t("sbFieldOrchNotePh"))}" value="${escapeHtml(draftPrefs.orchestration_note)}" />
      </div>`;

  const biasVal = normalizeExecutionBias(draftPrefs.execution_bias);
  const savedBiasVal = normalizeExecutionBias(prefsData.execution_bias);
  const autonomyVal = normalizeAutonomyLevel(draftPrefs.default_autonomy);
  const savedAutonomyVal = normalizeAutonomyLevel(prefsData.default_autonomy);
  const profileVal = normalizeDefaultProfile(draftPrefs.default_profile);
  const savedProfileVal = normalizeDefaultProfile(prefsData.default_profile);
  const elasticVal = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
  const savedElasticVal = normalizeQuotaElasticity(prefsData.quota_elasticity);
  const isEnabled = draftPrefs.codex_enabled !== false;
  const savedEnabled = prefsData.codex_enabled !== false;
  const savedExhaustedVal = normalizeExhaustedBehavior(prefsData.quota_exhausted_behavior);
  const biasLabelFor = (b: string): string =>
    b === "codex_heavy" ? t("sbBiasCodexHeavy") : b === "agy_heavy" ? t("sbBiasAgyHeavy") : t("sbBiasNative");
  const savedStratLabel = `${savedProfileVal} · ${biasLabelFor(savedBiasVal)}`;
  const savedReasoningLabel =
    prefsData.mode === "manual"
      ? t("sbStatusReasoningManual", {
          model: (prefsData.manual_model || "gpt-6.2-sol").replace(/^gpt-/i, ""),
          effort: prefsData.manual_reasoning_effort || "medium",
        })
      : t("sbStatusReasoningAuto", {
          model: (prefsData.auto_primary_model || "gpt-6.2-sol").replace(/^gpt-/i, ""),
          efforts: `${prefsData.auto_effort_by_stage.plan}/${prefsData.auto_effort_by_stage.execute}/${prefsData.auto_effort_by_stage.review}`,
        });
  const activeMark = (selected: boolean): string => (selected ? `<span aria-hidden="true">✓</span>` : "");
  const maxFiles = draftPrefs.routing_policy?.simple_gate?.max_files ?? 2;
  const maxLines = draftPrefs.routing_policy?.simple_gate?.max_changed_lines ?? 80;
  const policyVer = draftPrefs.routing_policy?.policy_version || "v3";
  const trackGateText =
    biasVal === "codex_heavy" ? t("trackPolicyCodexFirstGate") : t("trackPolicyBalancedGate");
  const enabledDirty = prefsLoaded && isEnabled !== savedEnabled;
  const viewDirty =
    prefsLoaded && (draftPrefs.sidebar_default_view === "session") !== (prefsData.sidebar_default_view === "session");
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
  const autonomyDesc =
    autonomyVal === "autopilot"
      ? t("sbAutonomyAutopilotDesc")
      : autonomyVal === "copilot"
        ? t("sbAutonomyCopilotDesc")
        : t("sbAutonomyCheckpointDesc");
  const profileChoices: { id: string; label: string }[] = [
    { id: "auto", label: t("sbProfileAuto") },
    ...(domainProfiles.length
      ? domainProfiles.map((p) => ({ id: p.id, label: `${p.name_zh || p.name} (${p.id})${p.builtin ? "" : " ★"}` }))
      : (draftPrefs.routing_policy?.builtin_profiles || [
          "software_engineering",
          "deep_debugging",
          "research_writing",
          "data_ai_automation",
          "security_audit",
          "general_auto",
        ]).map((id) => ({ id, label: id }))),
  ];
  if (!profileChoices.some((c) => c.id === profileVal)) {
    profileChoices.push({ id: profileVal, label: profileVal });
  }
  const profileOptsHtml = profileChoices
    .map((c) => `<option value="${escapeHtml(c.id)}" ${c.id === profileVal ? "selected" : ""}>${escapeHtml(c.label)}</option>`)
    .join("");
  const exhaustedVal = normalizeExhaustedBehavior(draftPrefs.quota_exhausted_behavior);
  const wrapupOwner = normalizeWrapupOwner(draftPrefs.handback_wrapup_owner);
  const wrapupReservePct = normalizeWrapupReservePct(draftPrefs.codex_wrapup_reserve_percent);
  const savedWrapupOwner = normalizeWrapupOwner(prefsData.handback_wrapup_owner);
  const savedWrapupReservePct = normalizeWrapupReservePct(prefsData.codex_wrapup_reserve_percent);
  const exhaustedDirty =
    prefsLoaded &&
    (exhaustedVal !== savedExhaustedVal ||
      wrapupOwner !== savedWrapupOwner ||
      (wrapupOwner === "codex" && wrapupReservePct !== savedWrapupReservePct));
  const exhaustedDesc =
    exhaustedVal === "ask_user"
      ? t("sbExhaustedAskUserDesc")
      : exhaustedVal === "wait_for_reset"
        ? t("sbExhaustedWaitResetDesc")
        : t("sbExhaustedAutoHandbackDesc");
  const leftDirty = isOrchLeftDirty();
  const rightDirty = isOrchRightDirty();
  const pendingTagHtml = `<span class="orch-pending-tag">${escapeHtml(t("orchPendingTag"))}</span>`;

  const toggleGridHtml = `<div class="orch-toggle-grid">
    <div class="orch-toggle-cell ${enabledDirty ? "is-dirty" : ""}">
      <div class="orch-toggle-head">
        <div class="orch-subhead">${escapeHtml(t("sbCodexSwitchTitle"))}</div>
        ${enabledDirty ? pendingTagHtml : ""}
      </div>
      <div class="orch-seg">
        <button type="button" class="orch-seg-btn ${isEnabled ? "is-active" : ""}" data-orch-enabled="true">${activeMark(isEnabled)}<span>${escapeHtml(t("sbCodexEnableBtn"))}</span></button>
        <button type="button" class="orch-seg-btn ${!isEnabled ? "is-active is-warn-tone" : ""}" data-orch-enabled="false">${activeMark(!isEnabled)}<span>${escapeHtml(t("sbCodexDisableBtn"))}</span></button>
      </div>
      <p class="orch-desc" ${!isEnabled ? 'style="color:var(--fg-warn);"' : ""}>${escapeHtml(isEnabled ? t("sbCodexEnabledHint") : t("sbCodexDisabledDesc"))}</p>
    </div>
    <div class="orch-toggle-cell ${viewDirty ? "is-dirty" : ""}">
      <div class="orch-toggle-head">
        <div class="orch-subhead">${escapeHtml(t("sbDefaultViewTitle"))}</div>
        ${viewDirty ? pendingTagHtml : ""}
      </div>
      <div class="orch-seg">
        <button type="button" class="orch-seg-btn ${draftPrefs.sidebar_default_view !== "session" ? "is-active" : ""}" data-orch-sidebar-view="all">${activeMark(draftPrefs.sidebar_default_view !== "session")}<span>${escapeHtml(t("sbDefaultViewAll"))}</span></button>
        <button type="button" class="orch-seg-btn ${draftPrefs.sidebar_default_view === "session" ? "is-active" : ""}" data-orch-sidebar-view="session">${activeMark(draftPrefs.sidebar_default_view === "session")}<span>${escapeHtml(t("sbDefaultViewSession"))}</span></button>
      </div>
      <p class="orch-desc">${escapeHtml(t("sbDefaultViewHint"))}</p>
    </div>
    <div class="orch-toggle-cell is-full ${stratDirty ? "is-dirty" : ""}">
      <div class="orch-toggle-head">
        <div class="orch-subhead">${escapeHtml(t("sbProfileTitle"))}</div>
        ${stratDirty ? pendingTagHtml : ""}
      </div>
      <div class="orch-field" style="margin-bottom:6px;">
        <select id="d-default-profile" class="orch-select mono">${profileOptsHtml}</select>
      </div>
      <p class="orch-desc">${escapeHtml(t("sbProfileDesc"))}</p>
      <div class="orch-subhead" style="margin-top:8px;">${escapeHtml(t("sbBiasTitle"))}</div>
      <div class="orch-seg is-3col">
        <button type="button" class="orch-seg-btn ${biasVal === "capability_native" ? "is-active" : ""}" data-orch-bias="capability_native">${activeMark(biasVal === "capability_native")}<span>${escapeHtml(t("sbBiasNative"))}</span></button>
        <button type="button" class="orch-seg-btn ${biasVal === "codex_heavy" ? "is-active" : ""}" data-orch-bias="codex_heavy">${activeMark(biasVal === "codex_heavy")}<span>${escapeHtml(t("sbBiasCodexHeavy"))}</span></button>
        <button type="button" class="orch-seg-btn ${biasVal === "agy_heavy" ? "is-active" : ""}" data-orch-bias="agy_heavy">${activeMark(biasVal === "agy_heavy")}<span>${escapeHtml(t("sbBiasAgyHeavy"))}</span></button>
      </div>
      <p class="orch-desc">${escapeHtml(biasDesc)}</p>
      <div class="orch-subhead" style="margin-top:8px;">${escapeHtml(t("sbAutonomyTitle"))}</div>
      <div class="orch-seg is-3col">
        <button type="button" class="orch-seg-btn ${autonomyVal === "autopilot" ? "is-active" : ""}" data-orch-autonomy="autopilot">${activeMark(autonomyVal === "autopilot")}<span>${escapeHtml(t("sbAutonomyAutopilot"))}</span></button>
        <button type="button" class="orch-seg-btn ${autonomyVal === "checkpoint" ? "is-active" : ""}" data-orch-autonomy="checkpoint">${activeMark(autonomyVal === "checkpoint")}<span>${escapeHtml(t("sbAutonomyCheckpoint"))}</span></button>
        <button type="button" class="orch-seg-btn ${autonomyVal === "copilot" ? "is-active" : ""}" data-orch-autonomy="copilot">${activeMark(autonomyVal === "copilot")}<span>${escapeHtml(t("sbAutonomyCopilot"))}</span></button>
      </div>
      <p class="orch-desc">${escapeHtml(autonomyDesc)}</p>
      <div class="orch-subhead" style="margin-top:8px;">${escapeHtml(t("sbElasticityTitle"))}</div>
      <label class="orch-check" style="margin-bottom:4px;">
        <input type="checkbox" id="d-elastic-enabled" ${elasticVal.enabled ? "checked" : ""} />
        <span>${escapeHtml(t("sbElasticityEnable"))}</span>
      </label>
      <div class="orch-seg is-3col">
        <button type="button" class="orch-seg-btn ${elasticVal.mode === "balanced" ? "is-active" : ""}" data-orch-elastic="balanced">${activeMark(elasticVal.mode === "balanced")}<span>${escapeHtml(t("sbElasticityBalanced"))}</span></button>
        <button type="button" class="orch-seg-btn ${elasticVal.mode === "conservative" ? "is-active" : ""}" data-orch-elastic="conservative">${activeMark(elasticVal.mode === "conservative")}<span>${escapeHtml(t("sbElasticityConservative"))}</span></button>
        <button type="button" class="orch-seg-btn ${elasticVal.mode === "aggressive" ? "is-active" : ""}" data-orch-elastic="aggressive">${activeMark(elasticVal.mode === "aggressive")}<span>${escapeHtml(t("sbElasticityAggressive"))}</span></button>
      </div>
      <p class="orch-desc">${escapeHtml(t("sbElasticityDesc"))}</p>
    </div>
    <div class="orch-toggle-cell is-full ${exhaustedDirty ? "is-dirty" : ""}">
      <div class="orch-toggle-head">
        <div class="orch-subhead">${escapeHtml(t("sbExhaustedBehaviorTitle"))}</div>
        ${exhaustedDirty ? pendingTagHtml : ""}
      </div>
      <div class="orch-seg is-3col" role="group" aria-label="${escapeHtml(t("sbExhaustedBehaviorTitle"))}">
        <button type="button" class="orch-seg-btn ${exhaustedVal === "auto_handback" ? "is-active" : ""}" data-orch-exhausted="auto_handback">${activeMark(exhaustedVal === "auto_handback")}<span>${escapeHtml(t("sbExhaustedAutoHandback"))}</span></button>
        <button type="button" class="orch-seg-btn ${exhaustedVal === "wait_for_reset" ? "is-active" : ""}" data-orch-exhausted="wait_for_reset">${activeMark(exhaustedVal === "wait_for_reset")}<span>${escapeHtml(t("sbExhaustedWaitReset"))}</span></button>
        <button type="button" class="orch-seg-btn ${exhaustedVal === "ask_user" ? "is-active" : ""}" data-orch-exhausted="ask_user">${activeMark(exhaustedVal === "ask_user")}<span>${escapeHtml(t("sbExhaustedAskUser"))}</span></button>
      </div>
      <p class="orch-desc">${escapeHtml(exhaustedDesc)}</p>
      <div class="orch-subhead" style="margin-top:6px;">${escapeHtml(t("sbWrapupSectionTitle"))}</div>
      <div class="orch-seg" role="group" aria-label="${escapeHtml(t("sbWrapupSectionTitle"))}">
        <button type="button" class="orch-seg-btn ${wrapupOwner === "antigravity" ? "is-active" : ""}" data-orch-wrapup="antigravity">${activeMark(wrapupOwner === "antigravity")}<span>${escapeHtml(t("sbWrapupOwnerAgy"))}</span></button>
        <button type="button" class="orch-seg-btn ${wrapupOwner === "codex" ? "is-active" : ""}" data-orch-wrapup="codex">${activeMark(wrapupOwner === "codex")}<span>${escapeHtml(t("sbWrapupOwnerCodex"))}</span></button>
      </div>
      ${
        wrapupOwner === "codex"
          ? `<div style="display:flex;align-items:center;gap:8px;margin-top:4px;flex-wrap:wrap;">
              <label for="d-wrapup-reserve" style="font-size:var(--fg-fs-xs);color:var(--fg-muted);">${escapeHtml(t("sbWrapupReserveLabel"))}</label>
              <input id="d-wrapup-reserve" class="orch-input mono tabular" type="number" min="0" max="20" step="1" value="${escapeHtml(String(wrapupReservePct))}" style="width:84px;height:28px;" />
            </div>`
          : ""
      }
      <p class="orch-desc">${escapeHtml(wrapupOwner === "codex" ? t("sbWrapupOwnerCodexDesc", { pct: wrapupReservePct }) : t("sbWrapupOwnerAgyDesc"))}</p>
    </div>
  </div>`;

  const modelBlockDirty =
    prefsLoaded &&
    (draftPrefs.mode !== prefsData.mode ||
      (draftPrefs.mode === "manual"
        ? (draftPrefs.manual_model || "gpt-6.2-sol") !== (prefsData.manual_model || "gpt-6.2-sol") ||
          (draftPrefs.manual_reasoning_effort || "medium") !== (prefsData.manual_reasoning_effort || "medium")
        : draftPrefs.auto_primary_model !== prefsData.auto_primary_model ||
          (draftPrefs.auto_review_model || "") !== (prefsData.auto_review_model || "") ||
          draftPrefs.auto_effort_by_stage.plan !== prefsData.auto_effort_by_stage.plan ||
          draftPrefs.auto_effort_by_stage.execute !== prefsData.auto_effort_by_stage.execute ||
          draftPrefs.auto_effort_by_stage.review !== prefsData.auto_effort_by_stage.review ||
          Boolean(draftPrefs.block_high_cost_models) !== Boolean(prefsData.block_high_cost_models) ||
          (draftPrefs.orchestration_note || "").trim() !== (prefsData.orchestration_note || "").trim()));
  const guardPct = Math.max(0, Math.min(50, Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5)));
  const creditDirty =
    prefsLoaded && JSON.stringify(pol) !== JSON.stringify(prefsData.reset_credit_policy);
  const tiboDirty =
    prefsLoaded && (draftPrefs.tibo_monitor_enabled !== false) !== (prefsData.tibo_monitor_enabled !== false);

  const qs = snapshot?.stats?.quality_summary;
  const firstPassLabel = qs?.first_pass_rate !== null && qs?.first_pass_rate !== undefined ? `${qs.first_pass_rate}%` : "—";
  const topBlockersLabel = qs?.top_blocker_categories?.length
    ? qs.top_blocker_categories.slice(0, 3).map((b) => `${b.category}(${b.count})`).join(", ")
    : "—";
  const profilesListHtml = domainProfiles.length
    ? domainProfiles
        .map(
          (p) => `<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:4px 0;border-bottom:1px solid var(--fg-border-soft);font-size:var(--fg-fs-xs);">
            <div><span class="mono" style="font-weight:600;">${escapeHtml(p.id)}</span> <span style="color:var(--fg-muted);">${escapeHtml(p.name_zh || p.name)} · ${escapeHtml(p.default_pattern)}</span></div>
            ${
              p.builtin
                ? `<span class="pill" style="font-size:10px;">built-in</span>`
                : `<button type="button" class="btn btn-subtle" style="height:22px;padding:0 8px;font-size:11px;" data-delete-profile="${escapeHtml(p.id)}">${escapeHtml(t("v3DeleteProfileBtn"))}</button>`
            }
          </div>`,
        )
        .join("")
    : "";
  const profilesAndQualityHtml = `
      <div class="orch-setting-block" style="margin-top:8px;">
        <div class="orch-toggle-head">
          <div class="orch-subhead">${escapeHtml(t("v3ProfilesTitle"))}</div>
          <button type="button" class="btn btn-subtle" id="d-toggle-custom-profile" style="height:24px;padding:0 8px;font-size:11px;">${escapeHtml(t("v3AddProfileBtn"))}</button>
        </div>
        <p class="orch-desc">${escapeHtml(t("v3ProfilesHint"))}</p>
        <div style="display:flex;flex-wrap:wrap;gap:10px;margin:6px 0;font-size:var(--fg-fs-xs);color:var(--fg-muted);">
          <span>${escapeHtml(t("v3QualityFirstPass"))}: <strong class="mono" style="color:var(--fg-text);">${escapeHtml(firstPassLabel)}</strong></span>
          <span>${escapeHtml(t("v3QualityReviews"))}: <strong class="mono" style="color:var(--fg-text);">${qs?.total_reviews ?? 0}</strong></span>
          <span>${escapeHtml(t("v3QualityWaveCalls"))}: <strong class="mono" style="color:var(--fg-text);">${qs?.wave_calls ?? 0}</strong></span>
          <span>${escapeHtml(t("v3QualityTopBlockers"))}: <strong class="mono" style="color:var(--fg-text);">${escapeHtml(topBlockersLabel)}</strong></span>
        </div>
        ${profilesListHtml}
        ${
          customProfileEditorOpen
            ? `<div style="margin-top:8px;display:flex;flex-direction:column;gap:6px;">
                <textarea id="d-custom-profile-json" class="orch-input mono" rows="10" style="width:100%;height:auto;padding:8px;font-size:11px;">${escapeHtml(customProfileJsonDraft)}</textarea>
                <div style="display:flex;gap:8px;justify-content:flex-end;">
                  <button type="button" class="btn btn-primary" id="d-save-custom-profile">${escapeHtml(t("v3SaveProfileBtn"))}</button>
                </div>
              </div>`
            : ""
        }
      </div>`;

  const strategyAndModelHtml = `
      <div class="orch-confirm" style="flex-direction:column;align-items:flex-start;gap:4px;margin:2px 0 6px;">
        <div style="display:flex;align-items:center;gap:6px;font-weight:var(--fg-w-semibold);font-size:var(--fg-fs-sm);color:var(--fg-text);">
          <span>${escapeHtml(t("trackPolicyTitle"))}</span>
          <span class="pill mono" style="font-size:var(--fg-fs-xs);padding:0 6px;">${escapeHtml(policyVer)}</span>
        </div>
        <div style="font-size:var(--fg-fs-sm);line-height:var(--fg-lh-base);color:var(--fg-text);">${escapeHtml(trackGateText)}</div>
        <div style="font-size:var(--fg-fs-sm);line-height:var(--fg-lh-base);color:var(--fg-muted);">${escapeHtml(t("trackSimpleRule", { files: maxFiles, lines: maxLines }))}</div>
        <div style="font-size:var(--fg-fs-sm);line-height:var(--fg-lh-base);color:var(--fg-muted);">${escapeHtml(t("trackComplexRule", { nextFiles: maxFiles + 1, lines: maxLines }))}</div>
      </div>
      <div class="orch-setting-block ${modelBlockDirty ? "is-dirty" : ""}">
        <div class="orch-toggle-head">
          <div class="orch-subhead">${escapeHtml(t("sbModelControlTitle"))}</div>
          ${modelBlockDirty ? pendingTagHtml : ""}
        </div>
        <div class="orch-seg">
          <button type="button" class="orch-seg-btn ${!isManual ? "is-active" : ""}" data-orch-mode="auto">${activeMark(!isManual)}<span>${escapeHtml(t("sbModeAuto"))}</span></button>
          <button type="button" class="orch-seg-btn ${isManual ? "is-active" : ""}" data-orch-mode="manual">${activeMark(isManual)}<span>${escapeHtml(t("sbModeManual"))}</span></button>
        </div>
        ${modelFields}
      </div>
      ${profilesAndQualityHtml}`;

  const globalStatusHtml = `<div class="orch-status-bar">
    <span style="font-weight:600;color:var(--fg-subtle);">${escapeHtml(t("sbStatusGlobalPrefix"))}</span>
    <span class="orch-chip ${savedEnabled ? "is-on" : "is-off"}"><span class="orch-chip-dot"></span>${escapeHtml(savedEnabled ? t("sbStatusSwitchOn") : t("sbStatusSwitchOff"))}</span>
    ${
      savedEnabled
        ? `<span class="orch-chip">${escapeHtml(t("sbStatusStrategy", { strategy: savedStratLabel }))}</span>
           <span class="orch-chip">${escapeHtml(savedReasoningLabel)}</span>
           ${
             savedExhaustedVal === "ask_user"
               ? `<span class="orch-chip">${escapeHtml(t("sbExhaustedAskChip"))}</span>`
               : savedExhaustedVal === "wait_for_reset"
                 ? `<span class="orch-chip">${escapeHtml(t("sbExhaustedWaitChip"))}</span>`
                 : ""
           }`
        : ""
    }
  </div>`;

  host.innerHTML = `<div class="orch-grid">
    <section class="fg-shell section">
      <div class="section-head" style="flex-wrap:wrap;gap:8px;">
        <span class="section-title">${ICONS.layers}<h2>${escapeHtml(t("sbMonitorGlobalTitle"))}</h2></span>
        ${leftDirty ? `<span class="orch-pending-tag">${escapeHtml(t("orchUnsavedBadge"))}</span>` : ""}
      </div>
      <p class="orch-desc">${escapeHtml(t("sbMonitorGlobalHint"))}</p>
      ${globalStatusHtml}
      ${toggleGridHtml}
      ${strategyAndModelHtml}
      <div class="orch-foot" style="gap:8px;flex-wrap:wrap;align-items:center;">
        ${leftDirty ? `<span class="orch-unsaved-hint">${escapeHtml(t("orchUnsavedSaveHint"))}</span>` : ""}
        ${leftDirty ? `<button type="button" class="btn btn-subtle" id="d-reset-model-prefs">${escapeHtml(t("orchDiscardBtn"))}</button>` : ""}
        <button type="button" class="btn btn-primary" id="d-save-model-prefs" ${prefsLoading || prefsLoadFailed ? "disabled" : ""}>${escapeHtml(t("sbSaveGlobalPolicy"))}</button>
      </div>
    </section>

    <section class="fg-shell section">
      <div class="section-head">
        <span class="section-title">${ICONS.gauge}<h2>${escapeHtml(t("sbQuotaDrawerTitle"))}</h2></span>
        <div class="controls">
          ${(() => {
            pendingRedeemKey = loadPendingRedeemKey();
            const activeAcc = accountPoolData?.accounts?.find((a) => a.is_active) || accountPoolData?.accounts?.[0] || null;
            const accLabel = (activeAcc?.id === "default" && activeAcc?.email) || activeAcc?.email || activeAcc?.label || accountPoolData?.active_account_label || "";
            return accLabel ? `<span class="pill pill-official">${escapeHtml(t("sbQuotaActiveAccount", { label: accLabel }))}</span>` : "";
          })()}
          ${rightDirty ? `<span class="orch-pending-tag">${escapeHtml(t("orchUnsavedBadge"))}</span>` : ""}
          <button type="button" class="btn btn-subtle" id="refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("quotaRefresh"))}</span></button>
        </div>
      </div>
      ${
        quotaData?.available
          ? `<div class="quota-grid">${renderQuotaWindow(formatQuotaWindowTitle(quotaData.primary?.window_minutes, t("quota5h")), quotaData.primary, false)}${renderQuotaWindow(formatQuotaWindowTitle(quotaData.secondary?.window_minutes, t("quotaWeekly")), quotaData.secondary, true)}</div>`
          : `<p class="notice">${escapeHtml(t("quotaUnavailable"))}</p>`
      }
      ${
        quotaData?.quota_guard?.paused
          ? (() => {
              const g = quotaData.quota_guard;
              const disp = g.disposition;
              const waitingRotation = Boolean(g.can_rotate || disp?.action_required === "wait_rotation");
              const askUser = disp?.action_required === "ask_user_choice";
              const bannerText = waitingRotation
                ? t("sbQuotaGuardRotateReady", { pct: g.threshold_percent ?? 5, next: g.next_available_account || "standby" })
                : askUser
                  ? t("sbQuotaGuardAskUserBanner", {
                      rem: formatQuotaPct(g.primary_remaining_percent ?? 0),
                      pct: g.threshold_percent ?? 5,
                      reset: g.resets_at_iso || String(g.resets_at || "—"),
                    })
                  : t("sbQuotaGuardPausedBanner", {
                      rem: formatQuotaPct(g.primary_remaining_percent ?? 0),
                      pct: g.threshold_percent ?? 5,
                      reset: g.resets_at_iso || String(g.resets_at || "—"),
                    });
              return `<div class="guard-banner is-paused" role="status">${escapeHtml(bannerText)}</div>`;
            })()
          : ""
      }
      <div class="orch-credit-row">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span class="pill ${credits > 0 ? "pill-run" : ""} mono tabular" style="font-weight:var(--fg-w-semibold);">${escapeHtml(t("quotaCredits", { n: credits }))}</span>
        </div>
        <button type="button" class="btn btn-subtle" id="d-open-redeem" ${(credits <= 0 && !pendingRedeemKey) || redeemingCredit ? "disabled" : ""}>
          <span>${escapeHtml(redeemingCredit ? t("sbUsingCredit") : t("sbUseResetCredit"))}</span>
        </button>
      </div>
      <p class="orch-desc">${escapeHtml(t("sbCreditScopeHint"))}</p>
      ${
        (quotaData?.reset_credits || []).filter((c) => c.status === "available" || c.status === "unknown").length >= 2
          ? `<div class="orch-field">
              <label for="d-credit-select">${escapeHtml(t("sbCreditSelectCard"))}</label>
              <select id="d-credit-select" class="orch-select">
                <option value="" ${!selectedCreditId ? "selected" : ""}>${escapeHtml(t("sbCreditAutoSelect"))}</option>
                ${(quotaData?.reset_credits || [])
                  .filter((c) => c.status === "available" || c.status === "unknown")
                  .map((c, idx) => `<option value="${escapeHtml(c.id)}" ${selectedCreditId === c.id ? "selected" : ""}>${escapeHtml(c.title || `${c.reset_type} #${idx + 1} (${c.id.slice(0, 8)})`)}</option>`)
                  .join("")}
              </select>
            </div>`
          : ""
      }
      ${
        quotaData?.reset_eligible_hint === false
          ? `<div class="credit-hint-box">${escapeHtml(t("sbCreditNotExhaustedHint"))}</div>`
          : ""
      }
      ${
        pendingRedeemKey && !redeemingCredit
          ? `<div class="credit-hint-box" style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <span>${escapeHtml(t("sbCreditRetryPendingHint"))}</span>
              <button type="button" class="btn btn-subtle" id="d-clear-pending-redeem" style="height:24px;padding:0 8px;font-size:var(--fg-fs-xs);flex:none;">${escapeHtml(t("sbCreditClearPending"))}</button>
            </div>`
          : ""
      }
      ${lastRedeemError ? `<div class="credit-error-box">${escapeHtml(lastRedeemError)}</div>` : ""}
      ${
        confirmResetOpen
          ? `<div class="orch-confirm">
              <span>${escapeHtml(t("sbUseResetConfirm"))}</span>
              <div class="controls">
                <button type="button" class="btn btn-danger" id="d-confirm-redeem" ${redeemingCredit ? "disabled" : ""}>${escapeHtml(t("sbConfirmYes"))}</button>
                <button type="button" class="btn btn-subtle" id="d-cancel-redeem">${escapeHtml(t("sbConfirmNo"))}</button>
              </div>
            </div>`
          : ""
      }
      <div class="orch-setting-block">
        <div class="orch-toggle-head">
          <div class="orch-subhead">${escapeHtml(t("sbQuotaGuardTitle"))}</div>
          <span class="pill mono tabular">≤ ${guardPct}%</span>
        </div>
        <p class="orch-desc">${escapeHtml(t("sbQuotaGuardDesc", { pct: guardPct }))}</p>
        <p class="orch-desc">${escapeHtml(t("sbQuotaGuardThresholdLabel"))}</p>
      </div>
      <section class="agy-auto-card ${creditDirty ? "is-dirty" : ""}">
        <div class="agy-auto-head">
          <div class="agy-auto-head-left">
            <span class="agy-auto-title">${escapeHtml(t("sbAutoCreditTitle"))}</span>
            <span class="agy-pill ${pol.allow_model_auto_use ? "is-ok" : ""}">${escapeHtml(pol.allow_model_auto_use ? t("codexWarmupOn") : t("codexWarmupOff"))}</span>
            ${creditDirty ? pendingTagHtml : ""}
          </div>
          <div class="agy-auto-head-right">
            <button type="button" class="agy-adv-btn ${dAutoCreditDetailsOpen ? "is-open" : ""}" data-d-auto-credit-details aria-expanded="${dAutoCreditDetailsOpen}">
              <span>${escapeHtml(dAutoCreditDetailsOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
              <span aria-hidden="true">${dAutoCreditDetailsOpen ? "▴" : "▾"}</span>
            </button>
            <button type="button" class="agy-switch" role="switch" aria-checked="${pol.allow_model_auto_use}" aria-label="${escapeHtml(t("sbAutoCreditEnable"))}" data-d-auto-credit-toggle>
              <span class="agy-switch-thumb"></span>
            </button>
          </div>
        </div>
        ${
          dAutoCreditDetailsOpen
            ? `<div class="agy-adv-panel">
                <div class="agy-toggle-desc">${escapeHtml(t("sbAutoCreditEnable"))}</div>
                ${
                  pol.allow_model_auto_use
                    ? `<div class="orch-field orch-field-inline">
                        <label for="d-cond-reserve">${escapeHtml(t("sbCondReserve"))}</label>
                        <input id="d-cond-reserve" class="orch-input mono tabular" type="number" min="0" max="20" step="1" value="${pol.min_reset_credits_reserve}" />
                      </div>
                      <p class="orch-desc">${escapeHtml(t("sbAutoCreditOrHint"))}</p>
                      ${renderResetScenarioBuilder(pol.scenarios, "d")}`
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
            ${draftPrefs.tibo_monitor_enabled !== false ? renderTiboSaysBadge(tiboData) : `<span class="agy-pill">${escapeHtml(t("codexWarmupOff"))}</span>`}
            ${tiboDirty ? pendingTagHtml : ""}
          </div>
          <div class="agy-auto-head-right">
            <button type="button" class="agy-adv-btn ${dTiboDetailsOpen ? "is-open" : ""}" data-d-tibo-details aria-expanded="${dTiboDetailsOpen}">
              <span>${escapeHtml(dTiboDetailsOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
              <span aria-hidden="true">${dTiboDetailsOpen ? "▴" : "▾"}</span>
            </button>
            <button type="button" class="agy-switch" role="switch" aria-checked="${draftPrefs.tibo_monitor_enabled !== false}" aria-label="${escapeHtml(t("tiboMonitorEnable"))}" data-d-tibo-toggle>
              <span class="agy-switch-thumb"></span>
            </button>
          </div>
        </div>
        ${
          dTiboDetailsOpen
            ? `<div class="agy-adv-panel">
                <div class="agy-toggle-desc">${escapeHtml(t("tiboMonitorEnable"))}</div>
                ${
                  draftPrefs.tibo_monitor_enabled !== false
                    ? `${renderTiboInsightsCard(tiboData)}
                      ${
                        tiboData?.checked_at
                          ? `<p class="orch-desc">${escapeHtml(t("tiboLastChecked", { time: formatRelativeAge(tiboData.checked_at) || "0s" }))} · ${escapeHtml(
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
                            )}</p>`
                          : ""
                      }
                      <div class="controls" style="justify-content:flex-start;">
                        <button type="button" class="btn btn-subtle" id="d-tibo-check-now" ${tiboChecking ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("tiboCheckNow"))}</span></button>
                        <button type="button" class="btn btn-subtle" data-open-url="https://x.com/thsottiaux">${ICONS.externalLink}<span>${escapeHtml(t("tiboVisitProfile"))}</span></button>
                      </div>`
                    : ""
                }
              </div>`
            : ""
        }
      </section>
      <div class="orch-foot" style="gap:8px;flex-wrap:wrap;align-items:center;">
        ${rightDirty ? `<span class="orch-unsaved-hint">${escapeHtml(t("orchUnsavedSaveHint"))}</span>` : ""}
        ${rightDirty ? `<button type="button" class="btn btn-subtle" id="d-reset-credit-policy">${escapeHtml(t("orchDiscardBtn"))}</button>` : ""}
        <button type="button" class="btn btn-primary" id="d-save-credit-policy" ${!prefsLoaded || prefsLoading || prefsLoadFailed ? "disabled" : ""}>${escapeHtml(t("sbSavePolicy"))}</button>
      </div>
    </section>
  </div>`;
}

function renderHealthCard(compact: boolean): string {
  const h = healthData;
  const authLabel = !h
    ? t("healthChecking")
    : h.auth_mode === "api_key"
      ? t("healthAuthApiKey")
      : t("healthAuthChatgpt");
  const badge = !h
    ? `<span class="pill">${escapeHtml(t("healthChecking"))}</span>`
    : h.ok
      ? `<span class="pill pill-official">${SHIELD_SVG} ${escapeHtml(t("healthVerified"))}</span>`
      : `<span class="pill pill-err">${escapeHtml(t("healthDegraded"))}</span>`;

  const rows: [string, string, boolean][] = [
    [t("healthProtocol"), h?.protocol || "codex app-server --stdio", true],
    [t("healthAuth"), authLabel, false],
    [t("healthProxy"), t("healthProxyNone"), false],
    [t("healthTelemetry"), t("healthTelemetryLocal"), false],
  ];
  if (!compact && h) {
    rows.push(
      [t("healthBinary"), h.codex_exe || "—", true],
      [t("healthPython"), `Python ${h.python_version || "—"} · v${h.server_version || "2.2.0"}`, true],
    );
    if (h.ui_bundles) {
      const bSummary = Object.entries(h.ui_bundles)
        .map(([k, v]) => `${k}.html (${v.exists ? `${Math.round(v.size_bytes / 1024)}KB` : "missing"})`)
        .join(" · ");
      rows.push([t("healthBundles"), bSummary, true]);
    }
  }

  return `
    <div class="${compact ? "fg-shell section" : ""}">
      ${compact ? `<div class="section-head"><span class="section-title">${SHIELD_SVG}<h2>${escapeHtml(t("healthTitle"))}</h2></span>${badge}</div>` : `<div class="controls" style="margin-bottom:8px;">${badge}</div>`}
      <div class="health-list">
        ${rows
          .map(
            ([k, v, mono]) => `<div class="health-row">
          <span class="health-key">${escapeHtml(k)}</span>
          <span class="health-val ${mono ? "mono" : ""}">${escapeHtml(v)}</span>
        </div>`,
          )
          .join("")}
      </div>
      ${
        h?.warnings?.length
          ? `<div class="guard-banner" style="margin-top:8px;flex-direction:column;gap:4px;overflow-wrap:anywhere;">
              <strong>${escapeHtml(t("healthWarningsTitle"))} (${h.warnings.length})</strong>
              ${h.warnings.map((w) => `<span style="overflow-wrap:anywhere;">• ${escapeHtml(w)}</span>`).join("")}
            </div>`
          : ""
      }
      ${h?.errors?.length ? `<div class="error" style="margin-top:8px;">${escapeHtml(h.errors.join(" | "))}</div>` : ""}
    </div>`;
}

function renderLive(calls: TelemetryRecord[]): string {
  if (!calls.length) return "";
  return `<section class="fg-shell section">
    <h2>${escapeHtml(t("liveTitle"))}</h2>
    <div class="live-list">${calls
      .map(
        (call) => `
      <article class="call">
        <div class="call-head">
          <div class="controls">
            <span class="pill pill-run"><span class="dot dot-pulse"></span>${escapeHtml(formatPublicToolName(call.tool))}</span>
            ${renderModelBadge(call.model)}${renderEffortPips(call.reasoning_effort)}
          </div>
          <div class="controls mono tabular call-meta">
            <span>${escapeHtml(shortCwd(call.cwd))}</span>
            <span data-clock="${escapeHtml(call.call_id)}">${formatDuration(call.elapsed_ms)}</span>
            ${
              call.job_id
                ? `<button type="button" class="btn btn-danger" data-cancel="${escapeHtml(call.job_id)}" ${cancellingJobIds.has(call.job_id) ? "disabled" : ""}>${escapeHtml(cancellingJobIds.has(call.job_id) ? t("cancelling") : t("cancel"))}</button>`
                : ""
            }
          </div>
        </div>
        ${call.prompt_preview ? `<p>${escapeHtml(call.prompt_preview)}</p>` : ""}
        ${call.steps?.length ? renderStepsStrip(call.steps, 5) : call.progress_note ? `<p class="muted">${escapeHtml(call.progress_note)}</p>` : ""}
      </article>`,
      )
      .join("")}</div>
  </section>`;
}

function renderChart(days: TelemetryDay[]): string {
  if (!days.length) {
    return `<section class="fg-shell section">
      <span class="section-title">${ICONS.chart}<h2>${escapeHtml(t("chartTitle"))}</h2></span>
      <p class="notice">${escapeHtml(t("chartEmpty"))}</p>
    </section>`;
  }
  const vals = days.map((d) => (chartMetric === "calls" ? d.calls : d.tokens));
  const maxVal = Math.max(1, ...vals);
  const lastIdx = days.length - 1;
  return `<section class="fg-shell section">
    <div class="section-head">
      <span class="section-title">${ICONS.chart}<h2>${escapeHtml(t("chartTitle"))}</h2></span>
      <div class="segmented" role="group">
        <button type="button" class="seg-btn" data-metric="calls" aria-pressed="${chartMetric === "calls"}">${escapeHtml(t("chartCalls"))}</button>
        <button type="button" class="seg-btn" data-metric="tokens" aria-pressed="${chartMetric === "tokens"}">${escapeHtml(t("chartTokens"))}</button>
      </div>
    </div>
    <div class="chart-stage">
      <div class="chart-gridlines" aria-hidden="true"><i></i><i></i><i></i></div>
      <div class="chart-bars">
        ${days
          .map((day, i) => {
            const val = chartMetric === "calls" ? day.calls : day.tokens;
            const pct = val > 0 ? Math.max(8, Math.round((val / maxVal) * 100)) : 3;
            const labelVal = chartMetric === "calls" ? String(day.calls) : formatTokens(day.tokens);
            return `<div class="chart-col ${i === lastIdx ? "is-today" : ""}">
              <div class="chart-tooltip mono tabular">
                <div style="font-weight:var(--fg-w-semibold);margin-bottom:2px;">${escapeHtml(day.date)}</div>
                <div>${escapeHtml(t("chartCalls"))}: <b>${day.calls}</b> · ${escapeHtml(t("filterFailed"))}: <b>${day.failed}</b></div>
                <div>Tokens: <b>${day.tokens.toLocaleString()}</b></div>
              </div>
              <span class="chart-val mono tabular">${escapeHtml(labelVal)}</span>
              <div class="chart-bar-wrap"><div class="chart-bar" style="height:${pct}%"></div></div>
              <span class="chart-day mono">${escapeHtml(day.label || day.date.slice(-5))}</span>
            </div>`;
          })
          .join("")}
      </div>
    </div>
  </section>`;
}

interface TrackedSessionOption {
  key: string;
  running: boolean;
  folder: string;
  title: string;
  fullCwd: string;
  count: number;
}

function leafFolderName(cwd?: string | null): string {
  if (!cwd) return "";
  const parts = cwd.trim().replace(/[\\/]+$/, "").split(/[\\/]+/).filter(Boolean);
  return parts[parts.length - 1] || "";
}

function isTempAskCwd(cwd?: string | null): boolean {
  if (!cwd) return true;
  return /(?:^|[\\/])codex-mcp-ask-[^\\/]+$/i.test(cwd.trim());
}

function extractTrackedSessions(snap: TelemetrySnapshot): TrackedSessionOption[] {
  const byKey = new Map<string, TrackedSessionOption>();
  const titles = snap.session_titles || {};
  const ingest = (rec: TelemetryRecord, running: boolean): void => {
    const rawKey = typeof rec.session_key === "string" ? rec.session_key.trim() : "";
    if (!rawKey) return;
    const cwd = (rec.cwd || "").trim();
    const folder = cwd && !isTempAskCwd(cwd) ? leafFolderName(cwd) : "";
    const title = typeof titles[rawKey] === "string" ? titles[rawKey].trim() : "";
    const existing = byKey.get(rawKey);
    if (existing) {
      existing.count += 1;
      if (running) existing.running = true;
      if (!existing.folder && folder) {
        existing.folder = folder;
        existing.fullCwd = cwd;
      } else if (!existing.fullCwd && cwd) {
        existing.fullCwd = cwd;
      }
      if (!existing.title && title) existing.title = title;
      return;
    }
    byKey.set(rawKey, {
      key: rawKey,
      running,
      folder,
      title,
      fullCwd: cwd,
      count: 1,
    });
  };
  for (const call of snap.active_calls || []) ingest(call, true);
  for (const call of snap.history || []) ingest(call, false);
  return [...byKey.values()];
}

function updateOrbHero(snap: TelemetrySnapshot): void {
  const { active_calls, stats } = snap;
  const allSessions = extractTrackedSessions(snap);
  const selectedSession = overviewSessionFilter
    ? allSessions.find((s) => s.key === overviewSessionFilter) || null
    : null;
  if (overviewSessionFilter && !selectedSession) {
    overviewSessionFilter = "";
  }
  const visibleSessions = allSessions.slice(0, 8);
  if (selectedSession && !visibleSessions.some((s) => s.key === selectedSession.key)) {
    visibleSessions.push(selectedSession);
  }
  const scopedActive = overviewSessionFilter
    ? active_calls.filter((c) => (c.session_key || "").trim() === overviewSessionFilter)
    : active_calls;
  const historyEntries = Array.isArray(snap.history) ? snap.history : [];
  const scopedHistory = overviewSessionFilter
    ? historyEntries.filter((c) => (c.session_key || "").trim() === overviewSessionFilter)
    : historyEntries;
  const primary = scopedActive[0];
  const rawLastHistory = scopedHistory[0];
  const lastHistory =
    rawLastHistory &&
    isQuotaFailureRecovered(rawLastHistory, quotaData, Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5))
      ? undefined
      : rawLastHistory;
  const phase = resolveOrbPhase(
    Boolean(primary),
    primary ? primary.status : lastHistory?.status,
    primary ? primary.steps : lastHistory?.steps,
  );
  const tone = phaseColor(phase);
  activeOrbPhase = phase;
  orbInstance?.setState(phase);

  const heroEl = document.getElementById("orb-hero");
  heroEl?.classList.toggle("fg-live-glow", Boolean(primary));

  const scopeSig = JSON.stringify([
    overviewSessionFilter,
    visibleSessions.map((s) => [s.key, s.running, s.folder, s.title, s.count]),
  ]);
  const scopeBarEl = document.getElementById("orb-scope-bar");
  if (scopeBarEl && domSig.get("orb-scope-bar") !== scopeSig) {
    domSig.set("orb-scope-bar", scopeSig);
    const chipsHtml = [
      `<button type="button" class="orb-scope-chip ${!overviewSessionFilter ? "is-active" : ""}" data-orb-session="" title="${escapeHtml(t("orbScopeAllTitle"))}"><span class="orb-scope-label">${escapeHtml(t("orbScopeAll"))}</span></button>`,
      ...visibleSessions.map((s) => {
        const shortId = s.key.slice(0, 8);
        const label =
          s.folder && s.title
            ? `${s.folder} · ${s.title}`
            : s.title
              ? s.title
              : s.folder
                ? `${s.folder} · ${shortId}`
                : t("orbScopeChatFallback", { id: shortId });
        const titlePrefix = s.title ? `${s.title} · ` : "";
        const title = `${titlePrefix}${t("orbScopeSessionTitle", { key: s.key, cwd: s.fullCwd || "—" })} (${s.count})`;
        return `<button type="button" class="orb-scope-chip ${overviewSessionFilter === s.key ? "is-active" : ""}" data-orb-session="${escapeHtml(s.key)}" title="${escapeHtml(title)}">${s.running ? '<span class="orb-scope-dot"></span>' : ""}<span class="orb-scope-label">${escapeHtml(label)}</span></button>`;
      }),
    ].join("");
    scopeBarEl.innerHTML = `<div class="orb-scope-chips">${chipsHtml}</div><span class="orb-scope-hint mono">${escapeHtml(t("orbScopeZeroToken"))}</span>`;
  }

  const scopedTotal = scopedActive.length + scopedHistory.length;
  const nowDate = new Date();
  const localToday = `${nowDate.getFullYear()}-${String(nowDate.getMonth() + 1).padStart(2, "0")}-${String(nowDate.getDate()).padStart(2, "0")}`;
  const todayStr = stats.daily_7d?.[stats.daily_7d.length - 1]?.date || localToday;
  const scopedToday = [...scopedActive, ...scopedHistory].filter((r) => r.date === todayStr).length;
  const scopedTokens = [...scopedActive, ...scopedHistory].reduce(
    (sum, r) => sum + (r.token_usage?.total_tokens || 0),
    0,
  );
  const scopedCompleted = scopedHistory.filter((r) => r.status === "completed").length;
  const scopedSuccessRate = scopedHistory.length ? Math.round((100 * scopedCompleted) / scopedHistory.length) : 100;

  const primaryJobId = primary?.job_id || "";
  const primaryCancelling = Boolean(primaryJobId && cancellingJobIds.has(primaryJobId));
  const heroSig = JSON.stringify([
    overviewSessionFilter,
    phase,
    primary?.call_id || lastHistory?.call_id || "none",
    primaryJobId,
    primaryCancelling,
    primary?.steps?.length || 0,
    primary?.steps?.[primary.steps.length - 1]?.label || "",
    overviewSessionFilter ? scopedTotal : stats.total_calls,
    overviewSessionFilter ? scopedToday : stats.today_calls,
    overviewSessionFilter ? scopedTokens : stats.avg_duration_ms,
  ]);
  if (domSig.get("orb-hero-content") === heroSig) return;
  domSig.set("orb-hero-content", heroSig);

  const titleEl = document.getElementById("orb-title");
  const chipEl = document.getElementById("orb-phase-chip");
  const pctEl = document.getElementById("orb-pct");
  const actionsEl = document.getElementById("orb-hero-actions");
  const subEl = document.getElementById("orb-sub");
  const progEl = document.getElementById("orb-progress");
  const stepsEl = document.getElementById("orb-steps");
  const footEl = document.getElementById("orb-foot");

  if (actionsEl) {
    actionsEl.innerHTML = primary && primaryJobId
      ? `<button type="button" class="btn btn-danger" data-cancel="${escapeHtml(primaryJobId)}" ${primaryCancelling ? "disabled" : ""} style="height:22px;padding:0 8px;font-size:var(--fg-fs-xs);">${escapeHtml(primaryCancelling ? t("cancelling") : t("cancel"))}</button>`
      : "";
  }

  if (chipEl) {
    if (primary || phase === "handed_back" || phase === "waiting_reset") {
      chipEl.hidden = false;
      chipEl.textContent = phaseBadgeLabel(phase);
      chipEl.style.color = tone;
      chipEl.style.background = `color-mix(in srgb, ${tone} 12%, transparent)`;
    } else {
      chipEl.hidden = true;
    }
  }

  const successRate = overviewSessionFilter
    ? scopedSuccessRate
    : stats.total_calls
      ? Math.round((100 * stats.success_count) / stats.total_calls)
      : 100;
  const hasAnyCalls = overviewSessionFilter ? scopedHistory.length > 0 : stats.total_calls > 0;
  if (primary) {
    const stepCount = primary.steps?.length || 0;
    const elapsed = formatDuration(primary.elapsed_ms);
    if (titleEl) {
      titleEl.innerHTML = `<span data-orb-clock="${escapeHtml(primary.call_id)}">${escapeHtml(phaseTitle(phase, elapsed))}</span>`;
    }
    const pct = Math.min(92, 16 + stepCount * 14);
    if (pctEl) pctEl.textContent = `${primary.model || "codex"} · ${pct}%`;
    if (subEl) subEl.textContent = primary.prompt_preview || primary.progress_note || shortCwd(primary.cwd);

    if (progEl) {
      const tickCount = 14;
      const doneTicks = Math.max(1, Math.round((pct / 100) * tickCount));
      progEl.innerHTML = `<div class="dot-progress">
        <div class="dot-pill shimmer-bar" style="width:${Math.max(18, Math.round(pct * 0.48))}%;background:${tone};opacity:0.94;"></div>
        <div class="dot-ticks">${Array.from(
          { length: tickCount },
          (_, i) => `<span class="dot-tick" style="${i < doneTicks ? `background:${tone};opacity:0.7;` : ""}"></span>`,
        ).join("")}</div>
      </div>`;
    }

    if (stepsEl) {
      const shown = (primary.steps || []).slice(-5);
      stepsEl.innerHTML = shown.length
        ? `<div class="orb-step-list">${shown
            .map((step, i) => {
              const active = i === shown.length - 1;
              return `<div class="orb-step-item ${active ? "is-active" : ""}">
                <span class="orb-step-icon ${active ? "is-pulse" : ""}" style="color:${active ? tone : "var(--fg-ok)"};">${active ? stepKindIcon(step.kind) : ICONS.check}</span>
                <span class="orb-step-label" title="${escapeHtml(step.label)}">${escapeHtml(step.label)}</span>
                <span class="mono subtle" style="font-size:var(--fg-fs-xs);">${escapeHtml(formatClockTime(step.ts))}</span>
              </div>`;
            })
            .join("")}</div>`
        : "";
    }
  } else {
    if (titleEl) titleEl.textContent = phaseTitle(phase, "");
    if (pctEl) pctEl.textContent = hasAnyCalls ? `${successRate}%` : "";
    if (subEl) subEl.textContent = lastHistory?.prompt_preview || t("orbIdleSub");
    if (progEl) {
      const tickCount = 14;
      progEl.innerHTML = `<div class="dot-progress">
        <div class="dot-pill" style="width:${hasAnyCalls ? Math.max(14, Math.round(successRate * 0.36)) : 14}%;background:${tone};"></div>
        <div class="dot-ticks">${Array.from({ length: tickCount }, () => '<span class="dot-tick"></span>').join("")}</div>
      </div>`;
    }
    if (stepsEl) stepsEl.innerHTML = "";
  }

  if (footEl) {
    footEl.innerHTML = overviewSessionFilter
      ? `<span>${escapeHtml(t("orbSessionFooterCalls", { total: scopedTotal, today: scopedToday }))}</span><span>${escapeHtml(t("orbSessionFooterTokens", { tokens: formatTokens(scopedTokens) }))}</span>`
      : `<span>${escapeHtml(t("orbCallsFooter", { total: stats.total_calls, today: stats.today_calls }))}</span><span>${escapeHtml(t("orbDurationFooter", { avg: formatDuration(stats.avg_duration_ms) }))}</span>`;
  }
}

function renderOverview(): void {
  if (!snapshot) return;
  const activePoolAccId = accountPoolData?.active_account_id;
  const snapQuota = snapshot.quota;
  const snapMatchesActive =
    !activePoolAccId || !snapQuota?.account_id || snapQuota.account_id === activePoolAccId;
  if (
    snapQuota &&
    snapMatchesActive &&
    (!quotaData ||
      (quotaData.account_id && activePoolAccId && quotaData.account_id !== activePoolAccId) ||
      (snapQuota.fetched_at ?? 0) > (quotaData.fetched_at ?? 0))
  ) {
    quotaData = snapQuota;
    renderDashboardAgyAlert();
    if (activeTab === "accounts") renderDashboardCodexAccounts();
  }
  const { active_calls, stats, defaults } = snapshot;

  setHtmlIfChanged(
    "top-status",
    `status:${active_calls.length}`,
    active_calls.length
      ? `<span class="pill pill-run"><span class="dot dot-pulse"></span>${escapeHtml(t("statusRunning", { n: active_calls.length }))}</span>`
      : `<span class="pill pill-ok"><span class="dot"></span>${escapeHtml(t("statusReady"))}</span>`,
  );

  const now = performance.now();
  activeClocks.clear();
  for (const call of active_calls) {
    activeClocks.set(call.call_id, now - (call.elapsed_ms || 0));
  }

  updateOrbHero(snapshot);

  const extraCalls = active_calls.length > 1 ? active_calls.slice(1) : [];
  setHtmlIfChanged(
    "live-overview",
    JSON.stringify(extraCalls.map((c) => [c.call_id, c.steps?.length || 0, cancellingJobIds.has(c.job_id || "")])),
    renderLive(extraCalls),
  );

  setHtmlIfChanged("overview-quota", quotaCardRenderKey(), renderQuotaCard());

  const successRate = stats.total_calls ? Math.round((100 * stats.success_count) / stats.total_calls) : 0;
  const models = [...stats.by_model].sort((a, b) => b.calls - a.calls);
  const top = models[0];
  const topModel = top?.model || defaults.default_model || "—";

  setHtmlIfChanged(
    "overview-kpis",
    JSON.stringify([
      stats.today_calls,
      stats.total_calls,
      stats.failed_count,
      stats.total_tokens,
      stats.cache_hit_rate,
      stats.avg_duration_ms,
      stats.p95_duration_ms,
      topModel,
      top?.calls || 0,
    ]),
    `<div class="kpi-grid">
      <article class="fg-shell fg-lift kpi-card">
        <div class="kpi-head"><h2>${escapeHtml(t("kpiCalls"))}</h2><span class="kpi-icon">${ICONS.bolt}</span></div>
        <div class="kpi-value tabular">${stats.today_calls} <span class="subtle" style="font-size:14px;font-weight:500;">/ ${stats.total_calls}</span></div>
        <div class="kpi-foot">${escapeHtml(stats.total_calls ? t("kpiSuccess", { rate: successRate, failed: stats.failed_count }) : t("kpiNoCalls"))}</div>
      </article>
      <article class="fg-shell fg-lift kpi-card">
        <div class="kpi-head"><h2>${escapeHtml(t("kpiTokens"))}</h2><span class="kpi-icon">${ICONS.chip}</span></div>
        <div class="kpi-value tabular">${formatTokens(stats.total_tokens)}</div>
        ${renderTokenVial(stats)}
        <div class="kpi-foot">${escapeHtml(t("kpiCacheHit", { rate: stats.cache_hit_rate.toFixed(0) }))}</div>
      </article>
      <article class="fg-shell fg-lift kpi-card">
        <div class="kpi-head"><h2>${escapeHtml(t("kpiLatency"))}</h2><span class="kpi-icon">${ICONS.clock}</span></div>
        <div class="kpi-value tabular">${formatDuration(stats.avg_duration_ms)}</div>
        <div class="kpi-foot">${escapeHtml(t("kpiP95", { p95: formatDuration(stats.p95_duration_ms) }))}</div>
      </article>
      <article class="fg-shell fg-lift kpi-card">
        <div class="kpi-head"><h2>${escapeHtml(t("kpiTopModel"))}</h2><span class="kpi-icon">${ICONS.spark}</span></div>
        <div class="kpi-value kpi-model mono">${escapeHtml(topModel)}</div>
        <div class="kpi-foot">${escapeHtml(top ? t("kpiTopCalls", { n: top.calls }) : "—")}</div>
      </article>
    </div>`,
  );

  setHtmlIfChanged(
    "overview-chart",
    JSON.stringify([chartMetric, stats.daily_7d]),
    renderChart(stats.daily_7d || []),
  );

  const maxCalls = Math.max(1, ...models.map((m) => m.calls));
  setHtmlIfChanged(
    "overview-models",
    JSON.stringify(models),
    `<section class="fg-shell section">
      <div class="section-head">
        <span class="section-title">${ICONS.layers}<h2>${escapeHtml(t("modelsShareTitle"))}</h2></span>
        <span class="mono subtle" style="font-size:var(--fg-fs-xs);">${escapeHtml(t("modelsCount", { n: models.length }))}</span>
      </div>
      ${
        models.length
          ? models
              .map(
                (m) => `
        <div class="model-row">
          <div class="call-head">
            ${renderModelBadge(m.model)}
            <span class="mono tabular muted" style="font-size:var(--fg-fs-xs);">${m.calls} · ${formatTokens(m.total_tokens)}</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width:${(100 * m.calls) / maxCalls}%"></div></div>
          <div class="controls">${Object.entries(m.efforts)
            .map(([eff, cnt]) => renderEffortPips(eff, cnt))
            .join("")}</div>
        </div>`,
              )
              .join("")
          : `<p class="notice">${escapeHtml(t("noModelUsage"))}</p>`
      }
    </section>`,
  );

  setHtmlIfChanged("overview-health", JSON.stringify(healthData), renderHealthCard(true));
}

function getFilteredHistory(): TelemetryRecord[] {
  if (!snapshot || !Array.isArray(snapshot.history)) return [];
  const q = searchQuery.trim().toLowerCase();
  return snapshot.history.filter((rec) => {
    if (modelFilter && rec.model !== modelFilter) return false;
    if (typeFilter === "task" && !rec.tool.includes("task")) return false;
    if (typeFilter === "ask" && !isCodexAskTool(rec.tool)) return false;
    if (typeFilter === "failed" && rec.status !== "failed") return false;
    if (typeFilter === "files" && !(rec.changed_files && rec.changed_files.length)) return false;
    if (!q) return true;
    const hay = [
      rec.prompt_preview,
      rec.summary_preview,
      rec.model,
      rec.thread_id || "",
      rec.cwd,
      ...(rec.changed_files || []).map((f) => f.path),
    ]
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });
}

function renderPaginationBar(
  kind: "history" | "threads",
  page: number,
  totalItems: number,
  pageSize: number,
): string {
  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));
  if (totalPages <= 1) return "";
  const current = Math.max(1, Math.min(page, totalPages));
  const pages: (number | "...")[] = [];
  for (let p = 1; p <= totalPages; p += 1) {
    if (p === 1 || p === totalPages || Math.abs(p - current) <= 1) {
      pages.push(p);
    } else if (pages[pages.length - 1] !== "...") {
      pages.push("...");
    }
  }
  const btns = pages
    .map((p) =>
      p === "..."
        ? `<span class="pager-ellipsis" aria-hidden="true">…</span>`
        : `<button type="button" class="pager-btn tabular ${p === current ? "is-active" : ""}" data-pager-kind="${kind}" data-pager-page="${p}" ${p === current ? 'aria-current="page"' : ""}>${p}</button>`,
    )
    .join("");
  return `<nav class="pager-bar" aria-label="Pagination">
    <span class="pager-info mono tabular">${escapeHtml(t("pagerInfo", { page: current, total: totalPages, count: totalItems }))}</span>
    <div class="pager-controls">
      <button type="button" class="pager-btn" data-pager-kind="${kind}" data-pager-page="${current - 1}" ${current <= 1 ? "disabled" : ""}>${escapeHtml(t("pagerPrev"))}</button>
      ${btns}
      <button type="button" class="pager-btn" data-pager-kind="${kind}" data-pager-page="${current + 1}" ${current >= totalPages ? "disabled" : ""}>${escapeHtml(t("pagerNext"))}</button>
    </div>
  </nav>`;
}

function syncHistoryPageSize(allowRerender = true): void {
  if (activeTab !== "timeline") return;
  const listEl = document.getElementById("history-list");
  if (!listEl) return;
  const avail = listEl.clientHeight;
  if (avail <= 0) return;
  const capKey = `${Math.round(avail)}|${historyPage}|${searchQuery}|${modelFilter}|${typeFilter}|${snapshot?.history?.length ?? 0}`;
  if (historyPageCap && historyPageCap.key !== capKey) {
    historyPageCap = null;
  }
  const gap = parseFloat(getComputedStyle(listEl).rowGap || "8") || 8;
  const collapsedRows = [...listEl.querySelectorAll<HTMLElement>(".hist-row:not([open])")];
  const measuredMax = collapsedRows.reduce((max, el) => Math.max(max, el.offsetHeight), 0);
  const rowH = measuredMax > 24 ? Math.max(62, measuredMax) : 66;
  const hasVisibleOpen = Boolean(listEl.querySelector(".hist-row[open]"));
  const overflowing = !hasVisibleOpen && listEl.scrollHeight > listEl.clientHeight + 2;
  let nextSize = historyPageSize;
  if (overflowing && historyPageSize > 1) {
    nextSize = Math.max(1, Math.min(historyPageSize - 1, Math.floor((avail + gap) / (rowH + gap))));
    historyPageCap = { key: capKey, maxFit: nextSize };
  } else if (!overflowing && !hasVisibleOpen) {
    if (collapsedRows.length >= historyPageSize) {
      const contentBottom = collapsedRows.reduce((max, el) => Math.max(max, el.offsetTop + el.offsetHeight), 0);
      const remaining = avail - contentBottom;
      if (remaining >= rowH + gap) {
        const extra = Math.floor(remaining / (rowH + gap));
        nextSize = Math.min(50, historyPageSize + extra);
      }
    } else if (collapsedRows.length > 0) {
      const capEstimate = Math.max(1, Math.min(50, Math.floor((avail + gap) / (rowH + gap))));
      if (capEstimate > historyPageSize) nextSize = capEstimate;
    }
  }
  if (historyPageCap && historyPageCap.key === capKey) {
    nextSize = Math.min(nextSize, historyPageCap.maxFit);
  }
  if (nextSize !== historyPageSize) {
    historyPageSize = nextSize;
    if (allowRerender) renderTimeline();
  }
}

function scheduleHistoryPageSync(): void {
  if (historyResizeRaf !== null) cancelAnimationFrame(historyResizeRaf);
  historyResizeRaf = requestAnimationFrame(() => {
    historyResizeRaf = null;
    syncHistoryPageSize(true);
  });
}

function renderTimeline(): void {
  if (!snapshot) return;
  const historyEntries = Array.isArray(snapshot.history) ? snapshot.history : [];
  const select = document.getElementById("history-model") as HTMLSelectElement | null;
  if (select) {
    const models = [...new Set(historyEntries.map((r) => r.model).filter(Boolean))].sort();
    const currentOpts =
      `<option value="">${escapeHtml(t("allModels"))}</option>` +
      models
        .map((m) => `<option value="${escapeHtml(m)}" ${m === modelFilter ? "selected" : ""}>${escapeHtml(m)}</option>`)
        .join("");
    if (select.innerHTML !== currentOpts) select.innerHTML = currentOpts;
  }

  const filtered = getFilteredHistory();
  const totalPages = Math.max(1, Math.ceil(filtered.length / historyPageSize));
  if (historyPage > totalPages) historyPage = totalPages;
  if (historyPage < 1) historyPage = 1;
  const startIdx = (historyPage - 1) * historyPageSize;
  const pageItems = filtered.slice(startIdx, startIdx + historyPageSize);

  const countEl = document.getElementById("history-count");
  if (countEl) countEl.textContent = t("timelineCount", { shown: filtered.length, total: historyEntries.length });

  const emptyEl = document.getElementById("history-empty");
  if (emptyEl) emptyEl.hidden = filtered.length > 0;

  const listSig = JSON.stringify([
    searchQuery,
    modelFilter,
    typeFilter,
    historyPage,
    historyPageSize,
    pageItems.map((r) => [r.call_id, r.status, expandedCallIds.has(r.call_id)]),
  ]);
  setHtmlIfChanged(
    "history-list",
    listSig,
    pageItems
      .map((rec) => {
        const open = expandedCallIds.has(rec.call_id);
        const isCompleted = rec.status === "completed";
        const isHandback = rec.status === "handed_back";
        const isWaiting = rec.status === "waiting_reset";
        const pillCls = isCompleted ? "pill-ok" : isHandback ? "pill-info" : isWaiting ? "pill-run" : "pill-err";
        const stateTag = isHandback
          ? `<span class="pill pill-info">${escapeHtml(t("phaseHandedBack"))}</span>`
          : isWaiting
            ? `<span class="pill pill-run">${escapeHtml(t("phaseWaitingReset"))}</span>`
            : "";
        const statusDetailHtml = isHandback
          ? rec.wrapup_summary
            ? `<div class="notice">${escapeHtml(rec.wrapup_owner === "codex" ? t("sbWrapupCardTitleCodex") : t("sbWrapupCardTitleAgy"))}：${escapeHtml(rec.wrapup_summary)}</div>`
            : ""
          : isWaiting
            ? `<div class="notice">${escapeHtml(t("sbWaitingResetCardTitle"))}${rec.resets_at_iso ? ` · ${escapeHtml(rec.resets_at_iso)}` : ""}</div>`
            : rec.error
              ? `<div class="error">${escapeHtml(rec.error)}</div>`
              : "";
        return `
        <details class="hist-row" data-call-id="${escapeHtml(rec.call_id)}" ${open ? "open" : ""}>
          <summary>
            <div class="call-head">
              <div class="controls">
                <span class="pill ${pillCls}"><span class="dot"></span>${escapeHtml(formatPublicToolName(rec.tool))}</span>
                ${stateTag}
                ${renderTrackBadge(rec.execution_track, rec.track_reasons)}
                ${renderModelBadge(rec.model)}
                ${renderEffortPips(rec.reasoning_effort)}
              </div>
              <div class="controls mono tabular call-meta">
                <span>${escapeHtml(formatClockTime(rec.timestamp))}</span>
                <span>${formatDuration(rec.duration_ms)}</span>
                ${rec.token_usage ? `<span>${formatTokens(rec.token_usage.total_tokens)}</span>` : ""}
              </div>
            </div>
            ${rec.prompt_preview ? `<p class="muted hist-preview">${escapeHtml(rec.prompt_preview)}</p>` : ""}
          </summary>
          <div class="hist-body">
            ${rec.changed_files?.length ? renderFileChips(rec.changed_files) : ""}
            ${rec.summary_preview ? renderLightMarkdown(rec.summary_preview) : ""}
            ${rec.diff_stat ? renderColorizedDiff(rec.diff_stat) : ""}
            ${statusDetailHtml}
            <div class="tokens">${renderTokenBreakdown(rec.token_usage)}</div>
            <div class="controls">
              ${rec.prompt_preview ? `<button type="button" class="btn btn-subtle" data-copy-prompt="${escapeHtml(rec.call_id)}">${ICONS.copy}<span>${escapeHtml(t("copyPrompt"))}</span></button>` : ""}
              ${rec.thread_id ? `<button type="button" class="btn btn-subtle" data-copy-thread="${escapeHtml(rec.thread_id)}">${ICONS.copy}<span>${escapeHtml(t("copyThread"))}</span></button>` : ""}
            </div>
          </div>
        </details>`;
      })
      .join(""),
  );
  const listEl = document.getElementById("history-list");
  if (listEl) listEl.classList.toggle("has-expanded", Boolean(listEl.querySelector(".hist-row[open]")));
  setHtmlIfChanged(
    "history-pager",
    JSON.stringify([historyPage, filtered.length, historyPageSize]),
    renderPaginationBar("history", historyPage, filtered.length, historyPageSize),
  );
  if (activeTab === "timeline") scheduleHistoryPageSync();
}

function renderUpdateSection(): string {
  const autoChecked = Boolean(prefsData.auto_check_update);
  const autoToggleHtml = `<label class="orch-check" style="margin-top:10px;">
    <input type="checkbox" id="d-auto-check-update" ${autoChecked ? "checked" : ""}/>
    <span>${escapeHtml(t("updAutoCheckLabel"))}</span>
  </label>`;

  if (!updateStatus) {
    return `<p class="notice">${escapeHtml(t("updNotChecked"))}</p>${autoToggleHtml}`;
  }

  if (updateStatus.supported === false) {
    return `<p class="notice">${escapeHtml(t("updNotGit"))}</p>${autoToggleHtml}`;
  }

  const metaLine = [
    updateStatus.current_version ? `v${updateStatus.current_version}` : "",
    updateStatus.branch || "",
    updateStatus.local_commit ? `#${updateStatus.local_commit}` : "",
    updateStatus.remote_commit && updateStatus.remote_commit !== updateStatus.local_commit
      ? `→ #${updateStatus.remote_commit}`
      : "",
  ]
    .filter(Boolean)
    .join(" · ");

  let statusPill = `<span class="pill pill-ok">${escapeHtml(t("updUpToDate"))}</span>`;
  let bodyHtml = "";

  if (!updateStatus.ok && updateStatus.error) {
    statusPill = `<span class="pill pill-err">${escapeHtml(t("updFailed", { err: updateStatus.error.slice(0, 90) }))}</span>`;
  } else if (updateStatus.updated) {
    const msg = updateStatus.restart_required
      ? t("updSuccessRestart", {
          prev: updateStatus.previous_commit || "-",
          curr: updateStatus.local_commit || "-",
        })
      : t("updSuccessUiOnly", {
          prev: updateStatus.previous_commit || "-",
          curr: updateStatus.local_commit || "-",
        });
    statusPill = `<span class="pill pill-ok">${escapeHtml(t("updUpToDate"))}</span>`;
    bodyHtml += `<p class="notice" style="color:var(--fg-ok);margin-top:8px;">${escapeHtml(msg)}</p>`;
    if (updateStatus.examples_updated) {
      bodyHtml += `<p class="notice" style="margin-top:4px;">${escapeHtml(t("updExamplesHint"))}</p>`;
    }
  } else if (updateStatus.has_update) {
    statusPill = `<span class="pill pill-accent">${escapeHtml(t("updAvailable", { n: updateStatus.behind_count || 0 }))}</span>`;
  }

  if (updateStatus.dirty) {
    bodyHtml += `<p class="notice" style="color:var(--fg-warn);margin-top:8px;">${escapeHtml(t("updDirtyWarn", { n: updateStatus.dirty_count || 1 }))}</p>`;
  } else if ((updateStatus.ahead_count || 0) > 0 && updateStatus.has_update) {
    bodyHtml += `<p class="notice" style="color:var(--fg-warn);margin-top:8px;">${escapeHtml(t("updDivergedWarn", { n: updateStatus.ahead_count || 0 }))}</p>`;
  }

  if (updateStatus.has_update && updateStatus.commits && updateStatus.commits.length) {
    bodyHtml += `<div style="margin-top:10px;display:grid;gap:4px;">${updateStatus.commits
      .map(
        (c) =>
          `<div style="display:flex;gap:8px;align-items:baseline;font-size:12px;"><span class="mono subtle">${escapeHtml(c.sha)}</span><span class="mono subtle">${escapeHtml(c.date)}</span><span style="color:var(--fg-ink);overflow-wrap:anywhere;">${escapeHtml(c.subject)}</span></div>`,
      )
      .join("")}</div>`;
  }

  let actionHtml = "";
  if (updateStatus.has_update && updateStatus.can_fast_forward) {
    actionHtml = confirmUpdateOpen
      ? `<div class="controls" style="margin-top:10px;">
          <span class="muted" style="font-size:12px;">${escapeHtml(t("updConfirmPrompt"))}</span>
          <button type="button" class="btn btn-primary" id="confirm-update-yes" ${applyingUpdate ? "disabled" : ""}>${escapeHtml(applyingUpdate ? t("updUpdating") : t("sbConfirmYes"))}</button>
          <button type="button" class="btn" id="confirm-update-no" ${applyingUpdate ? "disabled" : ""}>${escapeHtml(t("sbConfirmNo"))}</button>
        </div>`
      : `<div class="controls" style="margin-top:10px;">
          <button type="button" class="btn btn-primary" id="apply-update-btn" ${applyingUpdate ? "disabled" : ""}>${ICONS.download}<span>${escapeHtml(applyingUpdate ? t("updUpdating") : t("updApplyBtn"))}</span></button>
        </div>`;
  }

  return `<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">
    <span class="mono muted" style="font-size:12px;">${escapeHtml(metaLine)}</span>
    ${statusPill}
  </div>${bodyHtml}${actionHtml}${autoToggleHtml}`;
}

function renderSystem(): void {
  setHtmlIfChanged(
    "system-update",
    JSON.stringify({ updateStatus, checkingUpdate, applyingUpdate, confirmUpdateOpen, auto: Boolean(prefsData.auto_check_update) }),
    renderUpdateSection(),
  );
  const checkBtn = document.getElementById("check-update-btn") as HTMLButtonElement | null;
  if (checkBtn) {
    checkBtn.disabled = checkingUpdate || applyingUpdate;
    checkBtn.innerHTML = `${ICONS.refresh}<span>${escapeHtml(checkingUpdate ? t("updChecking") : t("updCheckBtn"))}</span>`;
  }
  setHtmlIfChanged("system-health", JSON.stringify(healthData), renderHealthCard(false));

  setHtmlIfChanged(
    "local-models",
    JSON.stringify(modelsData),
    !modelsData
      ? `<p class="notice">${escapeHtml(t("loadingModels"))}</p>`
      : !modelsData.models.length
        ? `<p class="notice">${escapeHtml(t("noModels"))}</p>`
        : `<div class="model-grid">${modelsData.models
            .map(
              (m) => `
          <article class="local-model">
            <div class="call-head">
              <h3 class="mono">${escapeHtml(m.id)}</h3>
              <div class="controls">
                ${m.is_configured_default ? `<span class="pill pill-ok">${escapeHtml(t("configuredDefault"))}</span>` : ""}
                ${m.is_cli_default ? `<span class="pill">${escapeHtml(t("cliDefault"))}</span>` : ""}
              </div>
            </div>
            ${m.description ? `<p class="muted">${escapeHtml(m.description)}</p>` : ""}
            <div class="controls">${m.supported_reasoning_efforts.map((e) => renderEffortPips(e)).join("")}</div>
          </article>`,
            )
            .join("")}</div>`,
  );

  const list = threadsData?.threads || [];
  const archivedCount =
    typeof threadsData?.archived_count === "number"
      ? threadsData.archived_count
      : list.filter((th) => th.conversation_state === "archived").length;
  const autoPruned = Number(threadsData?.auto_pruned_deleted || 0);
  const totalThreadPages = Math.max(1, Math.ceil(list.length / THREAD_PAGE_SIZE));
  if (threadPage > totalThreadPages) threadPage = totalThreadPages;
  if (threadPage < 1) threadPage = 1;
  const threadStart = (threadPage - 1) * THREAD_PAGE_SIZE;
  const threadSlice = list.slice(threadStart, threadStart + THREAD_PAGE_SIZE);

  setHtmlIfChanged(
    "thread-prune-actions",
    JSON.stringify([archivedCount, pruneThreadsInFlight]),
    archivedCount > 0
      ? `<button type="button" class="btn btn-subtle" id="prune-archived-threads" ${pruneThreadsInFlight ? "disabled" : ""}>${escapeHtml(t("threadPruneArchivedBtn", { n: archivedCount }))}</button>`
      : "",
  );
  setHtmlIfChanged(
    "thread-prune-note",
    JSON.stringify([autoPruned]),
    autoPruned > 0
      ? `<p class="notice" style="margin:0 0 6px;color:var(--fg-ok);">${escapeHtml(t("threadAutoPrunedHint", { n: autoPruned }))}</p>`
      : "",
  );
  setHtmlIfChanged(
    "thread-list",
    JSON.stringify([threadPage, threadSlice]),
    threadSlice.length
      ? threadSlice
          .map(
            (th) => `
        <article class="thread">
          <div class="call-head">
            <div class="controls">
              <span class="mono" style="font-size:12px;">${escapeHtml(th.thread_id)}</span>
              ${renderModelBadge(th.model)}
              ${renderEffortPips(th.reasoning_effort)}
              ${th.conversation_state === "archived" ? `<span class="pill" style="color:var(--fg-warn);border-color:color-mix(in srgb, var(--fg-warn) 45%, var(--fg-border));">${escapeHtml(t("threadArchivedBadge"))}</span>` : ""}
            </div>
            <div class="controls">
              <span class="muted" style="font-size:11.5px;">${escapeHtml(t("turnsCount", { n: th.turn_count }))}</span>
              <button type="button" class="btn btn-subtle" data-copy-thread="${escapeHtml(th.thread_id)}">${ICONS.copy}<span>${escapeHtml(t("copyThread"))}</span></button>
              <button type="button" class="btn btn-danger" data-close-thread="${escapeHtml(th.thread_id)}">${escapeHtml(t("threadUntrackBtn"))}</button>
            </div>
          </div>
          <span class="mono subtle" style="font-size:var(--fg-fs-xs);">${escapeHtml(th.session_title ? `${th.session_title} · ${th.cwd}` : th.cwd)}</span>
        </article>`,
          )
          .join("")
      : `<p class="notice">${escapeHtml(t("noThreads"))}</p>`,
  );
  setHtmlIfChanged(
    "thread-pager",
    JSON.stringify([threadPage, list.length, THREAD_PAGE_SIZE]),
    renderPaginationBar("threads", threadPage, list.length, THREAD_PAGE_SIZE),
  );
}

function renderAllData(): void {
  renderOverview();
  if (activeTab === "accounts") renderDashboardCodexAccounts();
  if (activeTab === "orchestration") renderOrchestration();
  renderTimeline();
  renderSystem();
}

function setError(message: string): void {
  const el = document.getElementById("telemetry-error");
  if (el) el.textContent = message;
}

async function fetchTelemetry(): Promise<void> {
  try {
    const prevActiveCount = snapshot?.active_calls?.length ?? 0;
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_GET_TELEMETRY, arguments: { limit: 120 } });
    const rawData = extractStructuredPayload<TelemetrySnapshot>(res);
    if (rawData) {
      const data = normalizeTelemetrySnapshot(rawData);
      snapshot = data;
      setError("");
      renderOverview();
      renderTimeline();
      const nextActiveCount = data.active_calls?.length ?? 0;
      if (prevActiveCount > 0 && nextActiveCount < prevActiveCount) {
        void fetchQuota(true);
      }
    }
  } catch (err) {
    setError(String(err));
  }
}

async function fetchHealth(): Promise<void> {
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_HEALTH, arguments: {} });
    const data = extractStructuredPayload<HealthPayload>(res);
    if (data) {
      healthData = data;
      setHtmlIfChanged("overview-health", JSON.stringify(healthData), renderHealthCard(true));
      setHtmlIfChanged("system-health", JSON.stringify(healthData), renderHealthCard(false));
    }
  } catch {
    // Health endpoint is best-effort.
  }
}

let dashQuotaPoolResyncInFlight = false;

async function fetchQuota(force = false): Promise<void> {
  const reqSeq = ++quotaReqSeq;
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_QUOTA, arguments: { force } });
    if (reqSeq !== quotaReqSeq) return;
    const data = extractStructuredPayload<QuotaPayload>(res);
    if (data) {
      if (data.rotated_to_account_id && data.rotated_to_account_id !== data.account_id) {
        quotaData = null;
        setHtmlIfChanged("overview-quota", "empty", renderQuotaCard());
        void fetchDashboardAccountPool().then((refreshed) => {
          if (!refreshed) void fetchQuota(true);
        });
        return;
      }
      if (
        accountPoolData?.active_account_id &&
        data.account_id &&
        data.account_id !== accountPoolData.active_account_id
      ) {
        quotaData = null;
        setHtmlIfChanged("overview-quota", "empty", renderQuotaCard());
        if (!dashQuotaPoolResyncInFlight) {
          dashQuotaPoolResyncInFlight = true;
          void fetchDashboardAccountPool()
            .then((refreshed) => {
              if (!refreshed) return fetchQuota(true);
            })
            .finally(() => {
              dashQuotaPoolResyncInFlight = false;
            });
        }
        return;
      }
      dashQuotaPoolResyncInFlight = false;
      quotaData = data;
      setHtmlIfChanged("overview-quota", quotaCardRenderKey(), renderQuotaCard());
      if (activeTab === "accounts") renderDashboardCodexAccounts();
      const activePoolEntry = accountPoolData?.accounts?.find((a) => a.is_active);
      if (
        data.available &&
        typeof data.fetched_at === "number" &&
        activePoolEntry &&
        (!activePoolEntry.last_checked_at || data.fetched_at > activePoolEntry.last_checked_at)
      ) {
        void fetchDashboardAccountPool();
      }
      if (prefsData.tibo_monitor_enabled !== false) void fetchDashboardTiboStatus(false);
      renderDashboardAgyAlert();
      if (snapshot) updateOrbHero(snapshot);
    }
  } catch {
    // Quota endpoint is best-effort.
  }
}

async function fetchSystem(): Promise<void> {
  systemLoaded = true;
  await Promise.all([
    fetchHealth(),
    app
      .callServerTool({ name: MCP_TOOLS.CODEX_APP_MODELS, arguments: {} })
      .then((res) => { modelsData = extractStructuredPayload<ModelListPayload>(res); })
      .catch(() => {}),
    app
      .callServerTool({ name: MCP_TOOLS.CODEX_APP_THREADS, arguments: { action: "list" } })
      .then((res) => { threadsData = extractStructuredPayload<ThreadListPayload>(res); })
      .catch(() => {}),
  ]);
  renderSystem();
}

function bindInputEvents(): void {
  document.getElementById("history-search")?.addEventListener("input", (e) => {
    searchQuery = (e.target as HTMLInputElement).value;
    historyPage = 1;
    renderTimeline();
  });
  document.getElementById("history-model")?.addEventListener("change", (e) => {
    modelFilter = (e.target as HTMLSelectElement).value;
    historyPage = 1;
    renderTimeline();
  });
}

root.addEventListener(
  "toggle",
  (event) => {
    const details = event.target as HTMLDetailsElement;
    const callId = details.dataset?.callId;
    if (!callId) return;
    if (details.open) expandedCallIds.add(callId);
    else expandedCallIds.delete(callId);
    const listEl = document.getElementById("history-list");
    if (listEl) listEl.classList.toggle("has-expanded", Boolean(listEl.querySelector(".hist-row[open]")));
  },
  true,
);

window.addEventListener("resize", () => {
  if (activeTab === "timeline") scheduleHistoryPageSync();
});

const busyRefreshIds = new Set<string>();

async function runRefreshAction(
  btnId: string,
  busyLabel: string,
  idleLabel: string,
  targetIds: string[],
  useTopLoader: boolean,
  task: () => Promise<void>,
): Promise<void> {
  if (busyRefreshIds.has(btnId)) return;
  busyRefreshIds.add(btnId);

  const getBtn = () => document.getElementById(btnId) as HTMLButtonElement | null;
  const getTargets = () =>
    targetIds
      .map((id) => {
        const el = document.getElementById(id);
        return (el?.querySelector<HTMLElement>(".fg-shell") || el) as HTMLElement | null;
      })
      .filter((el): el is HTMLElement => Boolean(el));

  const loader = useTopLoader ? document.getElementById("top-loader") : null;
  const startBtn = getBtn();
  if (startBtn) {
    startBtn.disabled = true;
    startBtn.classList.add("is-spinning");
    startBtn.innerHTML = `${ICONS.refresh}<span>${escapeHtml(busyLabel)}</span>`;
  }
  loader?.classList.add("is-active");
  const loadingTargets = getTargets();
  loadingTargets.forEach((el) => el.classList.add("is-reloading"));

  let failed = false;
  try {
    await Promise.all([
      task(),
      new Promise<void>((resolve) => window.setTimeout(resolve, 380)),
    ]);
  } catch {
    failed = true;
  } finally {
    loader?.classList.remove("is-active");
    loadingTargets.forEach((el) => el.classList.remove("is-reloading"));
    getTargets().forEach((el) => el.classList.remove("is-reloading"));
    busyRefreshIds.delete(btnId);
  }

  const endBtn = getBtn();
  if (failed) {
    if (endBtn) {
      endBtn.disabled = false;
      endBtn.classList.remove("is-spinning");
      endBtn.innerHTML = `${ICONS.refresh}<span>${escapeHtml(idleLabel)}</span>`;
    }
    showToast(t("refreshFailed"));
    return;
  }

  pulseReloaded(getTargets());
  if (endBtn) {
    endBtn.disabled = false;
    endBtn.classList.remove("is-spinning");
    endBtn.innerHTML = `<span class="pop-in inline-icon" style="color:var(--fg-ok);">${ICONS.check}</span><span>${escapeHtml(t("updated"))}</span>`;
    window.setTimeout(() => {
      const latestBtn = getBtn();
      if (latestBtn && !busyRefreshIds.has(btnId)) {
        latestBtn.innerHTML = `${ICONS.refresh}<span>${escapeHtml(idleLabel)}</span>`;
      }
    }, 1200);
  }
}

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
  if (button.hasAttribute("data-d-auto-credit-details")) {
    syncOrchDraftFromDom();
    dAutoCreditDetailsOpen = !dAutoCreditDetailsOpen;
    renderOrchestration();
    return;
  }
  if (button.hasAttribute("data-d-auto-credit-toggle")) {
    syncOrchDraftFromDom();
    draftPrefs.reset_credit_policy.allow_model_auto_use = !draftPrefs.reset_credit_policy.allow_model_auto_use;
    renderOrchestration();
    return;
  }
  if (button.hasAttribute("data-d-tibo-details")) {
    syncOrchDraftFromDom();
    dTiboDetailsOpen = !dTiboDetailsOpen;
    renderOrchestration();
    return;
  }
  if (button.hasAttribute("data-d-tibo-toggle")) {
    syncOrchDraftFromDom();
    draftPrefs.tibo_monitor_enabled = !(draftPrefs.tibo_monitor_enabled !== false);
    renderOrchestration();
    return;
  }
  if (button.dataset.codexAutoDetails === "d") {
    codexAutoDetailsOpen = !codexAutoDetailsOpen;
    renderDashboardCodexAccounts();
    return;
  }
  if (button.dataset.codexWarmupDetails === "d") {
    if (codexWarmupDetailsOpen) {
      const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
      warmupDraft = collectWarmupDraftFromDom(document, "d", base).draft;
    }
    codexWarmupDetailsOpen = !codexWarmupDetailsOpen;
    renderDashboardCodexAccounts();
    return;
  }
  if (button.dataset.codexAutoToggle === "d") {
    if (accountBusy) return;
    accountBusy = true;
    renderDashboardCodexAccounts();
    try {
      const next = !(prefsData.account_rotation_enabled !== false);
      await saveDashboardPrefs(
        { account_rotation_enabled: next, account_proactive_earliest_reset: next },
        { accountOnly: true, toastOnSuccess: t("agyToastAutoSaved") },
      );
    } finally {
      accountBusy = false;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.codexWarmupToggle === "d") {
    if (warmupSaving || warmupRunning) return;
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft, invalidTime } = collectWarmupDraftFromDom(document, "d", base);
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
    renderDashboardCodexAccounts();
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
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.codexWarmupAddSlot === "d") {
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft } = collectWarmupDraftFromDom(document, "d", base);
    if (draft.times.length < 6) {
      draft.times = [...draft.times, nextSuggestedWarmupSlot(draft.times)].sort();
      warmupDraft = draft;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.codexWarmupDelSlot === "d") {
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft } = collectWarmupDraftFromDom(document, "d", base);
    const idx = Number(button.dataset.slotIdx);
    if (draft.times.length > 1 && Number.isInteger(idx) && idx >= 0 && idx < draft.times.length) {
      draft.times = draft.times.filter((_, i) => i !== idx);
      warmupDraft = draft;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.codexWarmupScope === "d") {
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft } = collectWarmupDraftFromDom(document, "d", base);
    const nextScope = button.dataset.scope === "selected" ? "selected" : "all";
    draft.account_scope = nextScope;
    if (nextScope === "selected" && draft.account_ids.length === 0) {
      draft.account_ids = (accountPoolData?.accounts || []).filter((a) => a.enabled).map((a) => a.id);
    }
    warmupDraft = draft;
    renderDashboardCodexAccounts();
    return;
  }
  if (button.dataset.codexWarmupSave === "d") {
    if (warmupSaving || warmupRunning) return;
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft, invalidTime } = collectWarmupDraftFromDom(document, "d", base);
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
    renderDashboardCodexAccounts();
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
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.codexWarmupRun === "d") {
    if (warmupRunning || warmupSaving) return;
    const base = warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup);
    const { draft } = collectWarmupDraftFromDom(document, "d", base);
    const targetIds = draft.account_scope === "selected" && draft.account_ids.length > 0 ? draft.account_ids : undefined;
    warmupRunning = true;
    renderDashboardCodexAccounts();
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
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.codexBufferSave === "d") {
    if (accountBusy) return;
    const input = document.querySelector<HTMLInputElement>('[data-codex-buffer-input="d"]');
    const rawStr = (input?.value ?? "").trim();
    const raw = rawStr === "" ? Number.NaN : Number(rawStr);
    if (!Number.isFinite(raw) || raw < 0 || raw > 50) {
      showToast(t("agyToastAutoFailed"), true);
      return;
    }
    accountBusy = true;
    renderDashboardCodexAccounts();
    try {
      await saveDashboardPrefs(
        { quota_guard_5h_min_remaining_percent: raw },
        { accountOnly: true, toastOnSuccess: t("agyToastAutoSaved") },
      );
    } finally {
      accountBusy = false;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.openUrl) {
    await openExternalLink(app, button.dataset.openUrl);
    return;
  }
  if (button.id === "d-tibo-check-now") {
    triggerButtonSpin(button);
    if (quotaData?.mode !== "api_key") {
      await fetchQuota(true);
    }
    await fetchDashboardTiboStatus(true);
    showToast(t("updated"));
    return;
  }
  if (button.dataset.accCopyUrl) {
    await copyWithFeedback(button.dataset.accCopyUrl, t("accLoginCopyUrl"));
    flashCopyButton(button);
    return;
  }
  if (button.dataset.accBrowserLogin === "d") {
    accountBusy = true;
    renderDashboardCodexAccounts();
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
          syncDashboardLoginPolling(data.pool);
        }
        showToast(t("accLoginStartedToast"));
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
    } finally {
      accountBusy = false;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.accLoginCancel === "d") {
    accountBusy = true;
    renderDashboardCodexAccounts();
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
          syncDashboardLoginPolling(data.pool);
        }
        showToast(t("accLoginCancelledToast"));
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
    } finally {
      accountBusy = false;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.accRefresh === "d") {
    triggerButtonSpin(button);
    await Promise.allSettled([fetchQuota(true), fetchDashboardAccountPool()]);
    showToast(t("updated"));
    return;
  }
  if (button.dataset.accBest === "d") {
    accountBusy = true;
    renderDashboardCodexAccounts();
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_SWITCH, arguments: { account_id: "__best__" } });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ active_account?: { label?: string }; pool?: AccountPoolPayload }>(res);
        accountPoolReqSeq += 1;
        quotaReqSeq += 1;
        if (data?.pool) accountPoolData = data.pool;
        if (quotaData?.account_id && data?.pool?.active_account_id && quotaData.account_id !== data.pool.active_account_id) {
          quotaData = null;
        }
        showToast(t("accSwitchedBestToast", { label: data?.active_account?.label || "" }));
        await fetchQuota(true);
        await fetchDashboardAccountPool();
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("refreshFailed"), true);
    } finally {
      accountBusy = false;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.accSwitch === "d") {
    const accId = button.dataset.accId;
    if (!accId) return;
    accountBusy = true;
    renderDashboardCodexAccounts();
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_SWITCH, arguments: { account_id: accId } });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const data = extractStructuredPayload<{ active_account?: { label?: string }; pool?: AccountPoolPayload }>(res);
        accountPoolReqSeq += 1;
        quotaReqSeq += 1;
        if (data?.pool) accountPoolData = data.pool;
        if (quotaData?.account_id && data?.pool?.active_account_id && quotaData.account_id !== data.pool.active_account_id) {
          quotaData = null;
        }
        showToast(t("accSwitchedToast", { label: data?.active_account?.label || accId }));
        await fetchQuota(true);
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("refreshFailed"), true);
    } finally {
      accountBusy = false;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.dataset.accRemove === "d") {
    const accId = button.dataset.accId;
    if (!accId) return;
    accountBusy = true;
    renderDashboardCodexAccounts();
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_REMOVE, arguments: { account_id: accId } });
      const err = extractToolError(res);
      if (err) showToast(err, true);
      else {
        const prevActiveId = accountPoolData?.active_account_id;
        const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
        if (data?.pool) {
          accountPoolReqSeq += 1;
          accountPoolData = data.pool;
        }
        showToast(t("accRemovedToast"));
        const nextActiveId = data?.pool?.active_account_id;
        if (nextActiveId && (prevActiveId !== nextActiveId || (quotaData?.account_id && quotaData.account_id !== nextActiveId))) {
          quotaReqSeq += 1;
          if (quotaData?.account_id && quotaData.account_id !== nextActiveId) quotaData = null;
          await fetchQuota(true);
        }
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
    } finally {
      accountBusy = false;
      renderDashboardCodexAccounts();
    }
    return;
  }
  if (button.id === "d-clear-pending-redeem") {
    savePendingRedeemKey(null);
    lastRedeemError = null;
    renderOrchestration();
    return;
  }
  if (button.dataset.rcAddSc === "d") {
    syncOrchDraftFromDom();
    const list = draftPrefs.reset_credit_policy.scenarios;
    if (list.length < 12) {
      list.push({
        id: `sc-${Date.now().toString(36)}`,
        name: "",
        enabled: true,
        priority: 1,
        conditions: [defaultConditionForMetric("primary_remaining_percent", 1)],
      });
      renderOrchestration();
    }
    return;
  }
  if (button.dataset.rcPreset && button.dataset.rcPrefix === "d") {
    syncOrchDraftFromDom();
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
      renderOrchestration();
    }
    return;
  }
  if (button.dataset.rcDelSc === "d") {
    syncOrchDraftFromDom();
    const sIdx = Number(button.dataset.scIdx);
    const list = draftPrefs.reset_credit_policy.scenarios;
    if (list.length > 1 && sIdx >= 0 && sIdx < list.length) {
      list.splice(sIdx, 1);
      renderOrchestration();
    }
    return;
  }
  if (button.dataset.rcAddCond === "d") {
    syncOrchDraftFromDom();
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
      renderOrchestration();
    }
    return;
  }
  if (button.dataset.rcDelCond === "d") {
    syncOrchDraftFromDom();
    const sIdx = Number(button.dataset.scIdx);
    const cIdx = Number(button.dataset.condIdx);
    const sc = draftPrefs.reset_credit_policy.scenarios[sIdx];
    if (sc && sc.conditions.length > 1 && cIdx >= 0 && cIdx < sc.conditions.length) {
      sc.conditions.splice(cIdx, 1);
      renderOrchestration();
    }
    return;
  }
  if (button.dataset.accountsSubtab) {
    const nextSub = button.dataset.accountsSubtab === "codex" ? "codex" : "agy";
    if (accountsSubTab !== nextSub) {
      accountsSubTab = nextSub;
      root.querySelectorAll<HTMLButtonElement>("[data-accounts-subtab]").forEach((b) => {
        const active = b.dataset.accountsSubtab === accountsSubTab;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-selected", String(active));
      });
      const agySec = document.getElementById("dash-agy-section");
      const codexSec = document.getElementById("dash-codex-accounts-section");
      if (agySec) agySec.hidden = accountsSubTab !== "agy";
      if (codexSec) codexSec.hidden = accountsSubTab !== "codex";
      agyCtrl.mount(accountsSubTab === "agy" ? document.getElementById("dash-agy-host") : null);
      renderDashboardAgyAlert();
      if (accountsSubTab === "agy") {
        void agyCtrl.fetchOverview(false);
      } else {
        renderDashboardCodexAccounts();
        void fetchDashboardAccountPool();
        void fetchQuota(false);
      }
    }
    return;
  }
  if (button.dataset.pagerKind && button.dataset.pagerPage) {
    const nextPage = Number(button.dataset.pagerPage);
    if (Number.isFinite(nextPage) && nextPage >= 1) {
      if (button.dataset.pagerKind === "history") {
        historyPage = Math.floor(nextPage);
        renderTimeline();
      } else if (button.dataset.pagerKind === "threads") {
        threadPage = Math.floor(nextPage);
        renderSystem();
      }
    }
    return;
  }
  if (button.id === "prune-archived-threads") {
    if (pruneThreadsInFlight) return;
    pruneThreadsInFlight = true;
    renderSystem();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_THREADS,
        arguments: { action: "prune_archived" },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err);
      } else {
        const payload = extractStructuredPayload<{ pruned_count?: number }>(res);
        showToast(t("threadPrunedToast", { n: Number(payload?.pruned_count ?? 0) }));
      }
      await fetchSystem();
    } catch (caught) {
      showToast(extractToolError(null, caught) || t("refreshFailed"));
    } finally {
      pruneThreadsInFlight = false;
      renderSystem();
    }
    return;
  }
  if (button.id === "dash-codex-alert-open") {
    if (activeTab === "orchestration") {
      syncOrchDraftFromDom();
      if (isOrchLeftDirty() || isOrchRightDirty()) {
        const leave = await confirmDialog({
          title: t("orchLeaveConfirmTitle"),
          message: t("orchLeaveConfirmMsg"),
          confirmLabel: t("orchLeaveConfirmYes"),
          cancelLabel: t("sbConfirmNo"),
          tone: "danger",
        });
        if (!leave) return;
      }
    }
    activeTab = "accounts";
    accountsSubTab = "codex";
    renderShell();
    renderDashboardCodexAccounts();
    if (shouldAutoRefreshQuota(quotaData)) {
      void fetchQuota(isQuotaResetPassed(quotaData)).then(() => fetchDashboardAccountPool());
    } else {
      void fetchDashboardAccountPool();
    }
    return;
  }
  if (button.id === "dash-agy-alert-open") {
    if (activeTab === "orchestration") {
      syncOrchDraftFromDom();
      if (isOrchLeftDirty() || isOrchRightDirty()) {
        const leave = await confirmDialog({
          title: t("orchLeaveConfirmTitle"),
          message: t("orchLeaveConfirmMsg"),
          confirmLabel: t("orchLeaveConfirmYes"),
          cancelLabel: t("sbConfirmNo"),
          tone: "danger",
        });
        if (!leave) return;
      }
    }
    activeTab = "accounts";
    accountsSubTab = "agy";
    renderShell();
    void agyCtrl.fetchOverview(false);
    return;
  }
  if (button.dataset.tab) {
    const nextTab = button.dataset.tab as Tab;
    if (activeTab === "orchestration" && nextTab !== "orchestration") {
      syncOrchDraftFromDom();
      if (isOrchLeftDirty() || isOrchRightDirty()) {
        const leave = await confirmDialog({
          title: t("orchLeaveConfirmTitle"),
          message: t("orchLeaveConfirmMsg"),
          confirmLabel: t("orchLeaveConfirmYes"),
          cancelLabel: t("sbConfirmNo"),
          tone: "danger",
        });
        if (!leave) return;
      }
    }
    activeTab = nextTab;
    renderShell();
    if (activeTab === "accounts") {
      if (accountsSubTab === "agy") void agyCtrl.fetchOverview(false);
      else {
        if (shouldAutoRefreshQuota(quotaData)) {
          void fetchQuota(isQuotaResetPassed(quotaData)).then(() => fetchDashboardAccountPool());
        } else {
          void fetchDashboardAccountPool();
        }
      }
    }
    if (activeTab === "overview") {
      if (shouldAutoRefreshQuota(quotaData)) {
        void fetchQuota(isQuotaResetPassed(quotaData));
      }
    }
    if (activeTab === "system" && !systemLoaded) void fetchSystem();
    if (activeTab === "orchestration") {
      draftPrefs = structuredClone(prefsData);
      renderOrchestration();
      if (!modelsData) void fetchSystem().then(() => renderOrchestration());
      void fetchPrefs();
      void fetchDomainProfiles();
      if (prefsData.tibo_monitor_enabled !== false) void fetchDashboardTiboStatus(false);
    }
    return;
  }
  if (button.id === "d-reset-model-prefs") {
    draftPrefs.codex_enabled = prefsData.codex_enabled;
    draftPrefs.sidebar_default_view = prefsData.sidebar_default_view;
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
    renderOrchestration();
    return;
  }
  if (button.id === "d-reset-credit-policy") {
    draftPrefs.quota_guard_5h_min_remaining_percent = prefsData.quota_guard_5h_min_remaining_percent;
    draftPrefs.tibo_monitor_enabled = prefsData.tibo_monitor_enabled;
    draftPrefs.reset_credit_policy = structuredClone(prefsData.reset_credit_policy);
    renderOrchestration();
    return;
  }
  if (button.dataset.orchEnabled !== undefined) {
    syncOrchDraftFromDom();
    draftPrefs.codex_enabled = button.dataset.orchEnabled !== "false";
    renderOrchestration();
    return;
  }
  if (button.dataset.orchBias) {
    syncOrchDraftFromDom();
    draftPrefs.execution_bias = normalizeExecutionBias(button.dataset.orchBias);
    renderOrchestration();
    return;
  }
  if (button.dataset.orchAutonomy) {
    syncOrchDraftFromDom();
    draftPrefs.default_autonomy = normalizeAutonomyLevel(button.dataset.orchAutonomy);
    renderOrchestration();
    return;
  }
  if (button.dataset.orchElastic) {
    syncOrchDraftFromDom();
    const cur = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    draftPrefs.quota_elasticity = normalizeQuotaElasticity({ enabled: cur.enabled, mode: button.dataset.orchElastic });
    renderOrchestration();
    return;
  }
  if (button.id === "d-toggle-custom-profile") {
    syncOrchDraftFromDom();
    customProfileEditorOpen = !customProfileEditorOpen;
    renderOrchestration();
    return;
  }
  if (button.id === "d-save-custom-profile") {
    syncOrchDraftFromDom();
    try {
      const parsed = JSON.parse(customProfileJsonDraft);
      const res = await app.callServerTool({
        name: MCP_TOOLS.APP_PROFILES,
        arguments: { action: "save", profile: parsed },
      });
      if (res?.isError) {
        showToast(extractToolError(res) || t("sbSaveFailed"), true);
      } else {
        const data = extractStructuredPayload<{ profiles?: DomainProfilePayload[] }>(res);
        if (Array.isArray(data?.profiles)) domainProfiles = data.profiles;
        customProfileEditorOpen = false;
        renderOrchestration();
        showToast(t("sbSavedToast"));
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : t("sbSaveFailed"), true);
    }
    return;
  }
  if (button.dataset.deleteProfile) {
    const pid = button.dataset.deleteProfile;
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_PROFILES,
      arguments: { action: "delete", profile_id: pid },
    });
    if (res?.isError) {
      showToast(extractToolError(res) || t("sbSaveFailed"), true);
    } else {
      const data = extractStructuredPayload<{ profiles?: DomainProfilePayload[] }>(res);
      if (Array.isArray(data?.profiles)) domainProfiles = data.profiles;
      renderOrchestration();
      showToast(t("updated"));
    }
    return;
  }
  if (button.dataset.orchExhausted) {
    syncOrchDraftFromDom();
    draftPrefs.quota_exhausted_behavior = normalizeExhaustedBehavior(button.dataset.orchExhausted);
    renderOrchestration();
    return;
  }
  if (button.dataset.orchWrapup) {
    syncOrchDraftFromDom();
    draftPrefs.handback_wrapup_owner = normalizeWrapupOwner(button.dataset.orchWrapup);
    renderOrchestration();
    return;
  }
  if (button.dataset.orbSession !== undefined) {
    overviewSessionFilter = button.dataset.orbSession;
    if (snapshot) updateOrbHero(snapshot);
    return;
  }
  if (button.dataset.orchSidebarView) {
    syncOrchDraftFromDom();
    draftPrefs.sidebar_default_view = button.dataset.orchSidebarView === "session" ? "session" : "all";
    renderOrchestration();
    return;
  }
  if (button.dataset.orchMode) {
    syncOrchDraftFromDom();
    draftPrefs.mode = button.dataset.orchMode === "manual" ? "manual" : "auto";
    renderOrchestration();
    return;
  }
  if (button.id === "d-open-redeem") {
    syncOrchDraftFromDom();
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
    renderOrchestration();
    return;
  }
  if (button.id === "d-cancel-redeem") {
    syncOrchDraftFromDom();
    confirmResetOpen = false;
    renderOrchestration();
    return;
  }
  if (button.id === "d-confirm-redeem") {
    await redeemDashboardResetCredit();
    return;
  }
  if (button.id === "d-save-credit-policy") {
    if (!prefsLoaded || prefsLoading || prefsLoadFailed) return;
    syncOrchDraftFromDom();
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
    await saveDashboardPrefs(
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
  if (button.id === "d-save-model-prefs") {
    if (prefsLoading || prefsLoadFailed) return;
    syncOrchDraftFromDom();
    const sidebarView = draftPrefs.sidebar_default_view === "session" ? "session" : "all";
    const enabledVal = draftPrefs.codex_enabled === true;
    const exhaustedBehavior = normalizeExhaustedBehavior(draftPrefs.quota_exhausted_behavior);
    const wrapupOwner = normalizeWrapupOwner(draftPrefs.handback_wrapup_owner);
    const wrapupReserve = normalizeWrapupReservePct(draftPrefs.codex_wrapup_reserve_percent);
    const defaultProfile = normalizeDefaultProfile(draftPrefs.default_profile);
    const executionBias = normalizeExecutionBias(draftPrefs.execution_bias);
    const defaultAutonomy = normalizeAutonomyLevel(draftPrefs.default_autonomy);
    const quotaElasticity = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    if (draftPrefs.mode === "manual") {
      const m = (document.getElementById("d-manual-model") as HTMLSelectElement | null)?.value || "gpt-6.2-sol";
      const e = (document.getElementById("d-manual-effort") as HTMLSelectElement | null)?.value || "medium";
      await saveDashboardPrefs({
        codex_enabled: enabledVal,
        sidebar_default_view: sidebarView,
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
      const primary = (document.getElementById("d-auto-primary") as HTMLSelectElement | null)?.value || "gpt-6.2-sol";
      const review = (document.getElementById("d-auto-review") as HTMLSelectElement | null)?.value ?? "";
      const plan = (document.getElementById("d-stage-plan") as HTMLSelectElement | null)?.value || "medium";
      const execute = (document.getElementById("d-stage-execute") as HTMLSelectElement | null)?.value || "high";
      const reviewEffort = (document.getElementById("d-stage-review") as HTMLSelectElement | null)?.value || "medium";
      const bh = (document.getElementById("d-block-high-cost") as HTMLInputElement | null)?.checked ?? true;
      const nt = (document.getElementById("d-orch-note") as HTMLInputElement | null)?.value?.trim() || "";
      await saveDashboardPrefs({
        codex_enabled: enabledVal,
        sidebar_default_view: sidebarView,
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
        block_high_cost_models: bh,
        orchestration_note: nt,
      });
    }
    return;
  }
  if (button.dataset.metric) {
    chartMetric = button.dataset.metric as ChartMetric;
    renderOverview();
    return;
  }
  if (button.dataset.filter) {
    typeFilter = button.dataset.filter as TypeFilter;
    historyPage = 1;
    root.querySelectorAll<HTMLButtonElement>("[data-filter]").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.filter === typeFilter));
    });
    renderTimeline();
    return;
  }
  if (button.id === "auto") {
    autoRefresh = !autoRefresh;
    button.setAttribute("aria-pressed", String(autoRefresh));
    button.textContent = autoRefresh ? t("autoOn") : t("autoOff");
    scheduleDashTelemetryPoll();
    return;
  }
  if (button.id === "refresh") {
    const targets =
      activeTab === "overview"
        ? ["orb-hero", "overview-quota", "overview-kpis", "overview-chart"]
        : activeTab === "accounts"
          ? ["tab-accounts"]
          : activeTab === "timeline"
            ? ["tab-timeline"]
            : activeTab === "orchestration"
              ? ["tab-orchestration"]
              : ["tab-system"];
    void runRefreshAction("refresh", t("refreshing"), t("refresh"), targets, true, async () => {
      await Promise.all([
        fetchTelemetry(),
        fetchQuota(true).then(() => fetchDashboardAccountPool()),
        activeTab === "accounts" ? agyCtrl.fetchOverview(true) : Promise.resolve(),
        activeTab === "system" ? fetchSystem() : Promise.resolve(),
      ]);
    });
    return;
  }
  if (button.id === "refresh-quota") {
    void runRefreshAction("refresh-quota", t("refreshing"), t("quotaRefresh"), ["overview-quota"], false, async () => {
      await fetchQuota(true);
      await fetchDashboardAccountPool();
    });
    return;
  }
  if (button.id === "check-update-btn") {
    void checkPluginUpdate(false);
    return;
  }
  if (button.id === "apply-update-btn") {
    confirmUpdateOpen = true;
    renderSystem();
    return;
  }
  if (button.id === "confirm-update-no") {
    confirmUpdateOpen = false;
    renderSystem();
    return;
  }
  if (button.id === "confirm-update-yes") {
    void applyPluginUpdate();
    return;
  }
  if (button.id === "refresh-health") {
    void runRefreshAction("refresh-health", t("healthChecking"), t("healthRefresh"), ["tab-system"], false, async () => {
      await fetchHealth();
    });
    return;
  }
  if (button.id === "clear") {
    if (clearInFlight) return;
    clearInFlight = true;
    let confirmed = false;
    try {
      confirmed = await confirmDialog({
        title: t("clearConfirmTitle"),
        message: t("clearConfirm"),
        confirmLabel: t("clearHistory"),
        cancelLabel: t("sbConfirmNo"),
        tone: "danger",
      });
      if (!confirmed) return;
      const liveBtn = document.getElementById("clear") as HTMLButtonElement | null;
      if (liveBtn) liveBtn.disabled = true;
      const res = await app.callServerTool({ name: MCP_TOOLS.APP_CLEAR_TELEMETRY, arguments: {} });
      const err = extractToolError(res);
      if (err) {
        showToast(err);
        return;
      }
      showToast(t("clearedToast"));
      await fetchTelemetry();
    } catch (caught) {
      showToast(extractToolError(null, caught) || t("refreshFailed"));
    } finally {
      clearInFlight = false;
      const liveBtn = document.getElementById("clear") as HTMLButtonElement | null;
      if (liveBtn) {
        liveBtn.disabled = false;
        if (!confirmed) liveBtn.focus();
      }
    }
    return;
  }
  if (button.id === "export-json") {
    const json = JSON.stringify(getFilteredHistory(), null, 2);
    await copyWithFeedback(json, "JSON");
    flashCopyButton(button);
    showToast(t("exportedToast"));
    return;
  }
  if (button.id === "reset") {
    if (resetInFlight) return;
    resetInFlight = true;
    let confirmed = false;
    try {
      confirmed = await confirmDialog({
        title: t("resetConfirmTitle"),
        message: t("resetConfirm"),
        confirmLabel: t("resetServer"),
        cancelLabel: t("sbConfirmNo"),
        tone: "danger",
      });
      if (!confirmed) return;
      const liveBtn = document.getElementById("reset") as HTMLButtonElement | null;
      if (liveBtn) {
        liveBtn.disabled = true;
        triggerButtonSpin(liveBtn);
      }
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_THREADS, arguments: { action: "reset" } });
      const err = extractToolError(res);
      if (err) {
        showToast(err);
        return;
      }
      showToast(t("resetToast"));
      await fetchSystem();
    } catch (caught) {
      showToast(extractToolError(null, caught) || t("refreshFailed"));
    } finally {
      resetInFlight = false;
      const liveBtn = document.getElementById("reset") as HTMLButtonElement | null;
      if (liveBtn) {
        liveBtn.disabled = false;
        if (!confirmed) liveBtn.focus();
      }
    }
    return;
  }
  if (button.dataset.cancel) {
    const cancelJobId = button.dataset.cancel;
    if (cancellingJobIds.has(cancelJobId)) return;
    cancellingJobIds.add(cancelJobId);
    button.disabled = true;
    button.textContent = t("cancelling");
    if (snapshot) renderOverview();
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_CANCEL_TASK, arguments: { job_id: cancelJobId } });
      const err = extractToolError(res);
      if (err) {
        showToast(err);
      } else {
        const payload = extractStructuredPayload<{ status?: string; cancel_requested?: boolean }>(res);
        if (payload?.status === "cancelled" || payload?.cancel_requested === true) {
          showToast(t("cancelledToast"));
        }
      }
      await fetchTelemetry();
    } catch (caught) {
      showToast(extractToolError(null, caught) || t("refreshFailed"));
    } finally {
      cancellingJobIds.delete(cancelJobId);
      if (snapshot) renderOverview();
    }
    return;
  }
  if (button.dataset.closeThread) {
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_THREADS,
        arguments: { action: "close", thread_id: button.dataset.closeThread },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const payload = extractStructuredPayload<{ closed?: boolean }>(res);
        if (payload?.closed === false) {
          showToast(t("refreshFailed"), true);
        } else {
          showToast(t("closedThreadToast"));
        }
      }
      await fetchSystem();
    } catch (caught) {
      showToast(extractToolError(null, caught) || t("refreshFailed"), true);
    }
    return;
  }
  if (button.dataset.copyThread) {
    await copyWithFeedback(button.dataset.copyThread, "Thread ID");
    flashCopyButton(button);
    return;
  }
  if (button.dataset.copyPrompt && snapshot) {
    const rec = (snapshot.history || []).find((r) => r.call_id === button.dataset.copyPrompt);
    if (rec?.prompt_preview) {
      await copyWithFeedback(rec.prompt_preview, "Prompt");
      flashCopyButton(button);
    }
    return;
  }
  if (button.dataset.file) {
    const row = button.closest<HTMLElement>("[data-call-id]");
    const rec = (snapshot?.history || []).find((r) => r.call_id === row?.dataset.callId);
    await openFileInAuxPane(app, rec?.cwd || "", button.dataset.file);
  }
});

onLangChange(() => renderShell());

window.setInterval(() => {
  if (document.hidden) return;
  const now = performance.now();
  document.querySelectorAll<HTMLElement>("[data-clock]").forEach((clock) => {
    const start = activeClocks.get(clock.dataset.clock!);
    if (start !== undefined) clock.textContent = formatDuration(now - start);
  });
  document.querySelectorAll<HTMLElement>("[data-orb-clock]").forEach((el) => {
    const start = activeClocks.get(el.dataset.orbClock!);
    if (start !== undefined) {
      el.textContent = phaseTitle(activeOrbPhase, formatDuration(now - start));
    }
  });
}, 250);

function scheduleDashTelemetryPoll(): void {
  if (dashTelemetryPollTimer !== null) {
    window.clearTimeout(dashTelemetryPollTimer);
    dashTelemetryPollTimer = null;
  }
  if (dashTornDown || !autoRefresh || document.hidden) return;
  const hasActive = Boolean(snapshot?.active_calls?.length);
  const delayMs = hasActive ? 1000 : 3500;
  dashTelemetryPollTimer = window.setTimeout(() => {
    dashTelemetryPollTimer = null;
    if (!dashTornDown && autoRefresh && !document.hidden) {
      void fetchTelemetry().finally(() => scheduleDashTelemetryPoll());
    }
  }, delayMs);
}

const dashQuotaPollTimer = window.setInterval(() => {
  if (!dashTornDown && !document.hidden && autoRefresh) {
    if (shouldAutoRefreshQuota(quotaData)) {
      void fetchQuota(isQuotaResetPassed(quotaData));
    }
    setHtmlIfChanged("overview-quota", quotaCardRenderKey(), renderQuotaCard());
    if (activeTab === "accounts" && accountsSubTab === "codex") {
      renderDashboardCodexAccounts();
    }
  }
}, 30000);

const dashTiboPollTimer = window.setInterval(() => {
  if (!dashTornDown && !document.hidden && prefsData.tibo_monitor_enabled !== false) {
    void fetchDashboardTiboStatus(false);
  }
}, 30 * 60 * 1000);

app.onteardown = async () => {
  dashTornDown = true;
  agyCtrl.dispose();
  window.clearInterval(dashQuotaPollTimer);
  window.clearInterval(dashTiboPollTimer);
  if (dashTelemetryPollTimer !== null) {
    window.clearTimeout(dashTelemetryPollTimer);
    dashTelemetryPollTimer = null;
  }
  return {};
};

scheduleDashTelemetryPoll();

document.addEventListener("visibilitychange", () => {
  if (!dashTornDown && !document.hidden && autoRefresh) {
    void fetchTelemetry().finally(() => scheduleDashTelemetryPoll());
    if (shouldAutoRefreshQuota(quotaData)) {
      void fetchQuota(isQuotaResetPassed(quotaData)).then(() => {
        if (activeTab === "accounts") void fetchDashboardAccountPool();
      });
    } else if (activeTab === "accounts") {
      void fetchDashboardAccountPool();
    }
    void agyCtrl.fetchOverview(true);
    agyCtrl.syncPolling();
  } else {
    agyCtrl.stopPolling();
    if (dashTelemetryPollTimer !== null) {
      window.clearTimeout(dashTelemetryPollTimer);
      dashTelemetryPollTimer = null;
    }
  }
});

app.ontoolresult = (result) => {
  const rawData = extractStructuredPayload<TelemetrySnapshot & { account_pool?: AccountPoolPayload | null }>(result);
  if (rawData) {
    const data = normalizeTelemetrySnapshot(rawData);
    snapshot = data;
    if (data.account_pool) {
      const prevPoolAcc = accountPoolData?.active_account_id || null;
      const nextPoolAcc = data.account_pool.active_account_id || null;
      const activeChanged =
        Boolean(nextPoolAcc) &&
        ((Boolean(prevPoolAcc) && prevPoolAcc !== nextPoolAcc) ||
          (Boolean(quotaData?.account_id) && quotaData?.account_id !== nextPoolAcc));
      accountPoolReqSeq += 1;
      accountPoolData = data.account_pool;
      accountPoolError = null;
      if (activeChanged) {
        quotaReqSeq += 1;
        quotaData = null;
      }
      syncDashboardLoginPolling(data.account_pool);
      if (activeTab === "accounts") renderDashboardCodexAccounts();
      if (activeChanged) {
        void fetchQuota(true);
      }
    }
    renderOverview();
    renderTimeline();
    scheduleDashTelemetryPoll();
  }
};

app.onhostcontextchanged = (ctx) => {
  applyThemeFromContext(ctx);
  orbInstance?.redraw();
};
renderShell();

await app.connect();
applyThemeFromContext(app.getHostContext());
orbInstance?.redraw();
void fetchTelemetry();
void fetchHealth();
void fetchQuota(false);
void fetchPrefs();
void fetchDashboardAccountPool();
void agyCtrl.fetchOverview(true);

async function checkPluginUpdate(silent = false): Promise<void> {
  if (checkingUpdate || applyingUpdate) return;
  checkingUpdate = true;
  confirmUpdateOpen = false;
  renderSystem();
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_CHECK_UPDATE, arguments: { fetch: true } });
    const data = extractStructuredPayload<UpdateStatusPayload>(res);
    if (data) {
      updateStatus = data;
      if (!silent) {
        if (!data.ok && data.error) showToast(t("updFailed", { err: data.error.slice(0, 60) }));
        else if (data.has_update) showToast(t("updAvailable", { n: data.behind_count || 0 }));
        else if (data.supported !== false) showToast(t("updUpToDate"));
      }
      if (data.has_update) renderShell();
    }
  } catch (err) {
    if (!silent) showToast(t("updFailed", { err: String(err).slice(0, 60) }));
  } finally {
    checkingUpdate = false;
    renderSystem();
  }
}

async function applyPluginUpdate(): Promise<void> {
  if (applyingUpdate) return;
  applyingUpdate = true;
  renderSystem();
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_APPLY_UPDATE, arguments: {} });
    const data = extractStructuredPayload<UpdateStatusPayload>(res);
    if (data) {
      updateStatus = data;
      confirmUpdateOpen = false;
      if (data.ok && data.updated) {
        showToast(
          data.restart_required
            ? t("updSuccessRestart", { prev: data.previous_commit || "-", curr: data.local_commit || "-" })
            : t("updSuccessUiOnly", { prev: data.previous_commit || "-", curr: data.local_commit || "-" }),
        );
        renderShell();
      } else if (!data.ok && data.error) {
        showToast(t("updFailed", { err: data.error.slice(0, 60) }));
      }
    }
  } catch (err) {
    showToast(t("updFailed", { err: String(err).slice(0, 60) }));
  } finally {
    applyingUpdate = false;
    renderSystem();
  }
}

async function fetchDomainProfiles(): Promise<void> {
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_PROFILES,
      arguments: { action: "list" },
    });
    const data = extractStructuredPayload<{ profiles?: DomainProfilePayload[] }>(res);
    if (Array.isArray(data?.profiles) && !res?.isError) {
      domainProfiles = data.profiles;
      if (activeTab === "orchestration") renderOrchestration();
    }
  } catch {
    // Non-fatal: built-in profile IDs fall back from routing_policy.
  }
}

async function fetchPrefs(): Promise<void> {
  const seq = ++prefsReqSeq;
  prefsLoading = true;
  prefsLoadFailed = false;
  if (activeTab === "orchestration") renderOrchestration();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_GET_PREFS,
      arguments: {},
    });
    if (seq !== prefsReqSeq) return;
    const data = extractStructuredPayload<UserPrefsPayload>(res);
    if (data && !res?.isError) {
      const hadUnsaved = prefsLoaded && activeTab === "orchestration" && (isOrchLeftDirty() || isOrchRightDirty());
      prefsLoaded = true;
      prefsLoadFailed = false;
      prefsData = normalizePrefs(data);
      if (!hadUnsaved) draftPrefs = structuredClone(prefsData);
      if (prefsData.auto_check_update && !autoUpdateCheckedOnce) {
        autoUpdateCheckedOnce = true;
        void checkPluginUpdate(true);
      }
    } else {
      prefsLoadFailed = true;
    }
  } catch {
    if (seq === prefsReqSeq) prefsLoadFailed = true;
  } finally {
    if (seq === prefsReqSeq) {
      prefsLoading = false;
      if (activeTab === "accounts") {
        renderDashboardCodexAccounts();
        agyCtrl.render();
      }
      if (activeTab === "orchestration") renderOrchestration();
      renderDashboardAgyAlert();
      renderSystem();
    }
  }
}

async function saveDashboardPrefs(
  payload: Record<string, unknown>,
  options: { accountOnly?: boolean; strategyOnly?: boolean; exhaustedOnly?: boolean; toastOnSuccess?: string } = {},
): Promise<boolean> {
  const seq = options.accountOnly ? prefsReqSeq : ++prefsReqSeq;
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_SET_PREFS, arguments: payload });
    if (!options.accountOnly && seq !== prefsReqSeq) return false;
    const data = extractStructuredPayload<UserPrefsPayload>(res);
    if (data && !res?.isError) {
      const normalized = normalizePrefs(data);
      if (options.accountOnly) {
        prefsData.reset_credit_policy = structuredClone(normalized.reset_credit_policy);
        prefsData.auto_check_update = normalized.auto_check_update;
        prefsData.quota_guard_5h_min_remaining_percent = normalized.quota_guard_5h_min_remaining_percent;
        prefsData.tibo_monitor_enabled = normalized.tibo_monitor_enabled;
        prefsData.account_rotation_enabled = normalized.account_rotation_enabled;
        prefsData.account_proactive_earliest_reset = normalized.account_proactive_earliest_reset;
        draftPrefs.reset_credit_policy = structuredClone(normalized.reset_credit_policy);
        draftPrefs.auto_check_update = normalized.auto_check_update;
        draftPrefs.quota_guard_5h_min_remaining_percent = normalized.quota_guard_5h_min_remaining_percent;
        draftPrefs.tibo_monitor_enabled = normalized.tibo_monitor_enabled;
        draftPrefs.account_rotation_enabled = normalized.account_rotation_enabled;
        draftPrefs.account_proactive_earliest_reset = normalized.account_proactive_earliest_reset;
        void fetchQuota(false);
        void fetchDashboardTiboStatus(false);
        void fetchDashboardAccountPool();
      } else if (options.strategyOnly) {
        prefsLoadFailed = false;
        prefsData.execution_bias = normalized.execution_bias;
        draftPrefs.execution_bias = normalized.execution_bias;
      } else if (options.exhaustedOnly) {
        prefsLoadFailed = false;
        prefsData.quota_exhausted_behavior = normalized.quota_exhausted_behavior;
        draftPrefs.quota_exhausted_behavior = normalized.quota_exhausted_behavior;
      } else {
        const keepRightDraft = activeTab === "orchestration" && isOrchRightDirty();
        const savedRightDraft = keepRightDraft
          ? {
              quota_guard_5h_min_remaining_percent: draftPrefs.quota_guard_5h_min_remaining_percent,
              tibo_monitor_enabled: draftPrefs.tibo_monitor_enabled,
              reset_credit_policy: structuredClone(draftPrefs.reset_credit_policy),
            }
          : null;
        prefsLoadFailed = false;
        prefsData = normalized;
        draftPrefs = structuredClone(prefsData);
        if (savedRightDraft) {
          draftPrefs.quota_guard_5h_min_remaining_percent = savedRightDraft.quota_guard_5h_min_remaining_percent;
          draftPrefs.tibo_monitor_enabled = savedRightDraft.tibo_monitor_enabled;
          draftPrefs.reset_credit_policy = savedRightDraft.reset_credit_policy;
        }
      }
      if (activeTab === "accounts") renderDashboardCodexAccounts();
      if (activeTab === "orchestration") renderOrchestration();
      renderDashboardAgyAlert();
      renderSystem();
      showToast(options.toastOnSuccess || t("sbSavedToast"));
      return true;
    } else {
      const errText = Array.isArray(res?.content) ? String((res.content[0] as { text?: string } | undefined)?.text || "") : "";
      showToast(errText ? `${t("sbSaveFailed")}: ${errText.slice(0, 80)}` : t("sbSaveFailed"));
      return false;
    }
  } catch (err) {
    if (!options.accountOnly && seq !== prefsReqSeq) return false;
    const msg = err instanceof Error ? err.message : String(err || "");
    showToast(msg ? `${t("sbSaveFailed")}: ${msg.slice(0, 80)}` : t("sbSaveFailed"));
    return false;
  }
}

function syncDashboardLoginPolling(pool: AccountPoolPayload | null): void {
  const pl = pool?.pending_login;
  if (pl?.active) {
    if (loginPollTimer === null) {
      loginPollTimer = window.setInterval(() => {
        if (!document.hidden) void fetchDashboardAccountPool();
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

async function fetchDashboardAccountPool(): Promise<boolean> {
  const reqSeq = ++accountPoolReqSeq;
  accountPoolLoading = true;
  let triggeredQuotaRefresh = false;
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_STATUS, arguments: {} });
    if (reqSeq !== accountPoolReqSeq) return false;
    const toolErr = extractToolError(res);
    if (toolErr) {
      accountPoolError = toolErr;
    } else {
      const data = extractStructuredPayload<AccountPoolPayload>(res);
      if (data) {
        const prevPoolAcc = accountPoolData?.active_account_id || null;
        const activeChanged =
          Boolean(data.active_account_id) &&
          ((Boolean(prevPoolAcc) && prevPoolAcc !== data.active_account_id) ||
            (Boolean(quotaData?.account_id) && quotaData?.account_id !== data.active_account_id));
        accountPoolData = data;
        accountPoolError = null;
        if (activeChanged) {
          quotaReqSeq += 1;
          quotaData = null;
          triggeredQuotaRefresh = true;
          void fetchQuota(true);
        }
        syncDashboardLoginPolling(data);
      }
    }
  } catch (err) {
    if (reqSeq !== accountPoolReqSeq) return false;
    accountPoolError = extractToolError(null, err) || "Unavailable";
  } finally {
    if (reqSeq === accountPoolReqSeq) {
      accountPoolLoading = false;
      if (activeTab === "accounts") renderDashboardCodexAccounts();
      renderDashboardAgyAlert();
    }
  }
  return triggeredQuotaRefresh;
}

async function fetchDashboardTiboStatus(force = false): Promise<void> {
  if (tiboChecking) {
    tiboPendingRefresh = true;
    tiboPendingForce = tiboPendingForce || force;
    return;
  }
  tiboChecking = true;
  if (activeTab === "orchestration") renderOrchestration();
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_TIBO_STATUS, arguments: { force } });
    const data = extractStructuredPayload<TiboMonitorPayload>(res);
    if (data) tiboData = data;
  } catch {
    // Ignore transient monitor errors.
  } finally {
    tiboChecking = false;
    if (activeTab === "orchestration") renderOrchestration();
    if (tiboPendingRefresh) {
      const nextForce = tiboPendingForce;
      tiboPendingRefresh = false;
      tiboPendingForce = false;
      void fetchDashboardTiboStatus(nextForce);
    }
  }
}

async function redeemDashboardResetCredit(): Promise<void> {
  if (redeemingCredit) return;
  syncOrchDraftFromDom();
  if (!pendingRedeemKey) {
    const key = typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `reset-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
    savePendingRedeemKey(key);
  }
  lastRedeemError = null;
  redeemingCredit = true;
  renderOrchestration();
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
    if (data?.quota) {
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
    renderOrchestration();
  }
}

root.addEventListener("change", (event) => {
  const target = event.target as HTMLSelectElement | HTMLInputElement | null;
  if (!target) return;
  if (target.id === "d-auto-check-update") {
    void saveDashboardPrefs({ auto_check_update: (target as HTMLInputElement).checked }, { accountOnly: true });
    return;
  }
  if (target.id === "d-acc-rotation-chk") {
    void saveDashboardPrefs({ account_rotation_enabled: (target as HTMLInputElement).checked }, { accountOnly: true });
    return;
  }
  if (target.dataset.accPri === "d") {
    const accId = target.dataset.accId;
    const pri = Math.max(1, Math.min(99, Math.round(Number(target.value)) || 1));
    if (accId) {
      accountBusy = true;
      renderDashboardCodexAccounts();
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
          renderDashboardCodexAccounts();
        }
      })();
    }
    return;
  }
  if (activeTab !== "orchestration") return;
  syncOrchDraftFromDom();
  if (target.id === "d-auto-credit-chk" || target.id === "d-tibo-enable-chk") {
    renderOrchestration();
    return;
  }
  if (target.dataset.rcScPri === "d") {
    sortResetScenariosByPriority(draftPrefs.reset_credit_policy.scenarios);
    renderOrchestration();
    return;
  }
  if (target.dataset.rcCondPri === "d") {
    const sIdx = Number(target.dataset.scIdx);
    const sc = draftPrefs.reset_credit_policy.scenarios[sIdx];
    if (sc) {
      sortResetConditionsByPriority(sc.conditions);
      renderOrchestration();
    }
    return;
  }
  if (target.dataset.rcMetric === "d") {
    const sIdx = Number(target.dataset.scIdx);
    const cIdx = Number(target.dataset.condIdx);
    const sc = draftPrefs.reset_credit_policy.scenarios[sIdx];
    if (sc && sc.conditions[cIdx]) {
      sc.conditions[cIdx] = defaultConditionForMetric(target.value as ResetCreditMetric, sc.conditions[cIdx].priority);
      renderOrchestration();
    }
    return;
  }
  if (target.id === "d-manual-model") {
    const sup = getOrchSupportedEfforts(target.value);
    if (draftPrefs.manual_reasoning_effort && !sup.includes(draftPrefs.manual_reasoning_effort)) {
      draftPrefs.manual_reasoning_effort = sup[0] || "medium";
    }
    renderOrchestration();
  } else if (target.id === "d-auto-primary" || target.id === "d-auto-review") {
    const pEff = getOrchSupportedEfforts(draftPrefs.auto_primary_model);
    const rEff = getOrchSupportedEfforts(draftPrefs.auto_review_model || draftPrefs.auto_primary_model);
    if (!pEff.includes(draftPrefs.auto_effort_by_stage.plan)) draftPrefs.auto_effort_by_stage.plan = pEff[0] || "medium";
    if (!pEff.includes(draftPrefs.auto_effort_by_stage.execute)) draftPrefs.auto_effort_by_stage.execute = pEff[0] || "high";
    if (!rEff.includes(draftPrefs.auto_effort_by_stage.review)) draftPrefs.auto_effort_by_stage.review = rEff[0] || "medium";
    renderOrchestration();
  } else {
    renderOrchestration();
  }
});
