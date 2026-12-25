import "./zod-csp.js";
import { App } from "@modelcontextprotocol/ext-apps";
import { AGY_ACCOUNTS_CSS, AgyAccountsController } from "./agy-accounts.js";
import { onLangChange, t, toggleLang } from "./i18n.js";
import { ICONS } from "./icons.js";
import { renderLightMarkdown } from "./markdown.js";
import {
  ORCH_UI_CSS,
  profileShortLabel,
  formatGlobalRulesActionToast,
  renderCodexRuntimeDetailsPanel,
  renderElasticityControl,
  renderExhaustedAccordion,
  renderLiveIntelStrip,
  renderOrchestrationCockpit,
  renderOverviewIntelligenceCard,
  renderPiAgentDetailsPanel,
  renderPiEngineBadge,
  resolveEffectiveTwoStage,
  type ProfileCreatorTemplateStyle,
} from "./orchestration-ui.js";
import {
  createEmptyAgentsImportState,
  createEmptyAgentsModelDraft,
  createEmptyAgentsQuickAddState,
  getDraftCandidateModels,
  getEffectiveDraftSelectedModels,
  invalidateAgentsImportPreview,
  modelDraftFromEngine,
  renderAgentsHubPage,
  type AgentsFilterMode,
  type AgentsImportState,
  type AgentsModelCatalogDraft,
  type AgentsPanelMode,
  type AgentsQuickAddState,
} from "./agents-ui.js";
import {
  applyCustomEnginePreset,
  createEmptyCustomEngineDraft,
  customEngineDraftFromSummary,
  draftToCustomEnginePayload,
  isEngineVisibleInSidebar,
  parseModelListInput,
  readCustomEngineDraftFromDom,
  resolveEngineCatalog,
  type CustomEngineDraftState,
} from "./engine-ui.js";
import { ParticleOrb, resolveOrbPhase, type OrbState } from "./particle-orb.js";
import { sessionWave } from "./session-wave.js";
import {
  PROGRESS_UI_CSS,
  computeProgressSignature,
  formatDisplayPrompt,
  formatTokensWithScope,
  renderCallProgressBlock,
  renderCallStepsBlock,
  renderCompactPlanBadge,
  renderTaskRoleChip,
  resolveHonestActionCount,
} from "./progress-ui.js";
import { formatPublicToolName, isCodexAskTool, MCP_TOOLS } from "./tool-names.js";
import {
  APP_VERSION,
  applyThemeFromContext,
  clampQuotaRaw,
  CODEX_MARK_SVG,
  collectWarmupDraftFromDom,
  confirmDialog,
  copyWithFeedback,
  DEFAULT_CODEX_FALLBACK_MODEL,
  DEFAULT_REASONING_EFFORTS,
  defaultConditionForMetric,
  engineDisplayLabel,
  escapeHtml,
  extractStructuredPayload,
  extractToolError,
  flashCopyButton,
  formatClockTime,
  formatCompactMonthDayTime,
  formatDuration,
  formatQuotaPct,
  formatQuotaWindowTitle,
  formatRelativeAge,
  formatResetCreditExpiry,
  formatTokens,
  formatWindowLastResetLabel,
  FROSTED_BASE_CSS,
  GITHUB_REPO_URL,
  installInFlightToolQueue,
  isIndependentEngine,
  isQuotaFailureRecovered,
  isQuotaResetPassed,
  loadScopedPendingRedeemKey,
  nextSuggestedWarmupSlot,
  normalizeWarmupDraft,
  shouldAutoRefreshQuota,
  normalizeAutonomyLevel,
  normalizeCollaborationIntensity,
  normalizeDefaultProfile,
  normalizeExecutionEngine,
  normalizeExhaustedBehavior,
  normalizeProfileModelOverrides,
  normalizeQuotaElasticity,
  normalizeResetCreditPolicy,
  normalizeSharedUserPrefs,
  normalizeSidebarEngineVisibility,
  normalizeStageBindings,
  normalizeTelemetrySnapshot,
  openExternalLink,
  openFileInAuxPane,
  pulseReloaded,
  renderAccountPoolPanel,
  renderCodexAccountBadge,
  renderColorizedDiff,
  renderEffortPips,
  renderFileChips,
  renderGithubButton,
  renderLangButton,
  renderMiniRingSvg,
  renderModelBadge,
  renderResetScenarioBuilder,
  renderTiboInsightsCard,
  renderTiboLastResetBadge,
  renderTiboSaysBadge,
  renderTokenBreakdown,
  renderTokenVial,
  renderTrackBadge,
  resolvePhaseBadgeLabel,
  resolvePhaseColor,
  resolvePhaseTitle,
  resolveQuotaTone,
  resolveUpdateReminderKey,
  saveScopedPendingRedeemKey,
  setElementHtmlIfChanged,
  SHIELD_SVG,
  shortCwd,
  shouldShowUpdateReminder,
  showToast,
  sortResetConditionsByPriority,
  sortResetScenariosByPriority,
  syncResetScenariosFromDom,
  triggerButtonSpin,
  type AccountPoolPayload,
  type ConsumeResetCreditPayload,
  type DailyWarmupConfig,
  type DomainProfilePayload,
  type EngineSummaryPayload,
  type EngineTestResultPayload,
  type StageKey,
  type GlobalRulesPayload,
  type PiAgentActionPayload,
  type PiAgentStatusPayload,
  type HealthPayload,
  type ModelListPayload,
  type ProfileModelOverrideEntry,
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
${ORCH_UI_CSS}
${PROGRESS_UI_CSS}
body { padding: clamp(12px, 2vw, 22px); }
.dash-wrap { container-type: inline-size; max-width: 1096px; margin: 0 auto; }
.dash { display: grid; gap: 13px; }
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
.bento > * { min-width: 0; display: flex; flex-direction: column; }
.bento > * > .section { flex: 1 1 auto; display: flex; flex-direction: column; }
#overview-models .section { gap: 10px; }
#overview-intel .profile-dist-list { flex: 1 1 auto; display: flex; flex-direction: column; justify-content: flex-start; }
#overview-health .health-list { flex: 1 1 auto; display: flex; flex-direction: column; justify-content: space-between; gap: 0; }
#overview-health .health-row { padding: 7px 0; border-bottom: 1px solid color-mix(in srgb, var(--fg-border) 65%, transparent); }
#overview-health .health-row:first-child { padding-top: 2px; }
#overview-health .health-row:last-child { padding-bottom: 2px; border-bottom: none; }

.call, .local-model, .thread, .hist-row {
  min-width: 0; padding: 10px 12px;
  border: 1px solid var(--fg-border); border-radius: var(--fg-radius-sm);
  background: var(--fg-surface-2);
}
.call { display: grid; gap: 8px; border-color: color-mix(in srgb, var(--fg-warn) 32%, var(--fg-border)); }
.call-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px 10px; }
.call p, .hist-body p, .local-model p { white-space: pre-wrap; overflow-wrap: anywhere; font-size: var(--fg-fs-base); line-height: var(--fg-lh-base); }
.call-meta { font-size: var(--fg-fs-sm); color: var(--fg-muted); }

.orb-hero {
  --sb-blue: #2563eb;
  --sb-violet: #7c3aed;
  --sb-brand: #4f46e5;
  --sb-emerald: #10b981;
  --sb-wave-a: var(--sb-blue);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--sb-emerald);
  position: relative;
  display: grid; gap: 11px; padding: 14px 15px; min-width: 0; overflow: hidden;
  border-color: color-mix(in srgb, var(--sb-brand) 22%, var(--fg-border));
  background:
    linear-gradient(142deg, color-mix(in srgb, var(--sb-blue) 5%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-violet) 4%, var(--fg-surface)) 48%, var(--fg-surface) 88%);
}
[data-theme="dark"] .orb-hero {
  --sb-blue: #60a5fa;
  --sb-violet: #a78bfa;
  --sb-brand: #818cf8;
  --sb-emerald: #34d399;
  border-color: color-mix(in srgb, var(--sb-brand) 28%, var(--fg-border));
  background:
    linear-gradient(142deg, color-mix(in srgb, var(--sb-blue) 10%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-violet) 9%, var(--fg-surface)) 48%, var(--fg-surface) 88%);
}
.orb-hero > * { min-width: 0; }
.orb-hero-banner {
  position: relative;
  overflow: hidden;
  border-radius: 12px;
  padding: 10px 12px;
  border: 1px solid color-mix(in srgb, var(--sb-brand) 22%, var(--fg-border));
  background: linear-gradient(112deg, color-mix(in srgb, var(--sb-blue) 9%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-brand) 4%, var(--fg-surface)) 50%, color-mix(in srgb, var(--sb-violet) 10%, var(--fg-surface)) 100%);
}
[data-theme="dark"] .orb-hero-banner {
  border-color: color-mix(in srgb, var(--sb-brand) 30%, var(--fg-border));
  background: linear-gradient(112deg, color-mix(in srgb, var(--sb-blue) 14%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-brand) 8%, var(--fg-surface)) 50%, color-mix(in srgb, var(--sb-violet) 15%, var(--fg-surface)) 100%);
}
.orb-hero-banner .session-wave {
  position: absolute; top: 0; right: 0; height: 100%; width: 52%;
  pointer-events: none; z-index: 0; opacity: 0.72;
  mask-image: linear-gradient(90deg, transparent, black 42%);
  -webkit-mask-image: linear-gradient(90deg, transparent, black 42%);
}
.orb-hero-banner[data-phase="idle"] .session-wave { opacity: 0.36; }
.orb-hero-banner[data-phase="failed"] {
  --sb-wave-a: var(--fg-err);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--fg-err);
  border-color: color-mix(in srgb, var(--fg-err) 34%, var(--fg-border));
}
.orb-hero-banner[data-phase="executing"],
.orb-hero-banner[data-phase="waiting_reset"] {
  --sb-wave-node: var(--fg-warn);
}
.orb-hero-banner .orb-hero-top { position: relative; z-index: 1; }
@media (prefers-reduced-motion: no-preference) {
  .orb-hero-banner[data-live="true"] .session-wave .wave-strands {
    animation: dash-wave-drift 4.5s ease-in-out infinite alternate;
  }
  .orb-hero-banner[data-live="true"] .session-wave .wave-dots {
    animation: dash-wave-drift 3.2s ease-in-out infinite alternate-reverse;
  }
}
@keyframes dash-wave-drift { to { transform: translateX(-18px); } }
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
.quota-grid.single { grid-template-columns: 1fr; }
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
.quota-fill.q-info { background: var(--fg-info); }
.quota-fill.q-warn { background: var(--fg-warn); }
.quota-fill.q-err { background: var(--fg-err); }
.quota-rem.is-ok { color: var(--fg-ok); }
.quota-rem.is-info { color: var(--fg-info); }
.quota-rem.is-warn { color: var(--fg-warn); }
.quota-rem.is-err { color: var(--fg-err); }
.quota-foot { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; font-size: var(--fg-fs-xs); color: var(--fg-subtle); line-height: 1.35; }
.quota-foot span { white-space: nowrap; }
.quota-foot .quota-last-reset { opacity: 0.78; font-size: 11px; }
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
body.is-timeline-view #dash-update-alert-host,
body.is-timeline-view #dash-agy-alert-host { flex: none; }
#dash-update-alert-host:empty,
#dash-agy-alert-host:empty { display: none; }
.dash-update-alert {
  display: flex; align-items: center; justify-content: space-between; gap: 10px 14px; flex-wrap: wrap;
  padding: 9px 13px; border-radius: var(--fg-radius-sm);
  border: 1px solid color-mix(in srgb, #6366f1 38%, var(--fg-border));
  background: linear-gradient(120deg, color-mix(in srgb, #2563eb 8%, var(--fg-surface)), color-mix(in srgb, #7c3aed 8%, var(--fg-surface)));
  box-shadow: 0 1px 6px color-mix(in srgb, #4f46e5 10%, transparent);
}
[data-theme="dark"] .dash-update-alert {
  border-color: color-mix(in srgb, #818cf8 42%, var(--fg-border));
  background: linear-gradient(120deg, color-mix(in srgb, #3b82f6 14%, var(--fg-surface)), color-mix(in srgb, #8b5cf6 14%, var(--fg-surface)));
}
.dash-update-main { display: flex; align-items: center; gap: 8px 12px; flex-wrap: wrap; min-width: 0; }
.dash-update-title {
  display: inline-flex; align-items: center; gap: 7px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold);
  color: color-mix(in srgb, #4f46e5 86%, var(--fg-text));
}
[data-theme="dark"] .dash-update-title { color: #a5b4fc; }
.dash-update-dot {
  width: 7px; height: 7px; border-radius: 50%; flex: none;
  background: #10b981;
  box-shadow: 0 0 0 2.5px color-mix(in srgb, #10b981 24%, transparent);
}
.dash-update-meta { font-size: var(--fg-fs-xs); color: var(--fg-muted); }
.dash-update-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-left: auto; }
.dash-update-actions .btn { height: 26px; padding: 0 10px; font-size: var(--fg-fs-xs); }
.dash-update-actions .btn-update-brand {
  background: linear-gradient(110deg, #2563eb, #7c3aed); color: #ffffff; border-color: transparent;
}
.dash-update-actions .btn-update-brand:hover:not(:disabled) { filter: brightness(1.07); }
.dash-update-close {
  width: 24px; height: 24px; padding: 0; border: 0; border-radius: 7px;
  background: transparent; color: var(--fg-muted); cursor: pointer;
  display: grid; place-items: center; font-size: 16px; line-height: 1;
  transition: background 140ms ease, color 140ms ease;
}
.dash-update-close:hover { background: color-mix(in srgb, var(--fg-text) 10%, transparent); color: var(--fg-text); }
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
.orch-grid { display: grid; gap: 13px; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: stretch; }
.orch-grid > .section { display: flex; flex-direction: column; gap: 11px; }
.orch-stack { display: grid; gap: 12px; }
@container (max-width: 780px) { .orch-grid { grid-template-columns: 1fr; } }
.acc-sub-tabs {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px; padding: 3px;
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

type Tab = "overview" | "accounts" | "agents" | "orchestration" | "timeline" | "system";
type TypeFilter = "all" | "task" | "ask" | "failed" | "files";
type ChartMetric = "calls" | "tokens";

const DEFAULT_EFFORTS: string[] = [...DEFAULT_REASONING_EFFORTS];
const REDEEM_KEY_STORAGE = "codex_mcp_pending_redeem_key";
const DEFAULT_PREFS: UserPrefsPayload = {
  codex_enabled: false,
  default_profile: "auto",
  collaboration_intensity: "standard",
  default_autonomy: "checkpoint",
  quota_elasticity: { enabled: false, mode: "balanced" },
  profile_model_overrides: {},
  mode: "auto",
  manual_model: DEFAULT_CODEX_FALLBACK_MODEL,
  manual_reasoning_effort: "medium",
  auto_primary_model: DEFAULT_CODEX_FALLBACK_MODEL,
  auto_review_model: "",
  auto_effort_by_stage: {
    plan: "medium",
    execute: "high",
    review: "medium",
  },
  block_high_cost_models: false,
  auto_check_update: true,
  dismissed_update_version: "",
  slim_codex_runtime: true,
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
  return {
    ...normalizeSharedUserPrefs(raw, DEFAULT_PREFS, prefsData?.routing_policy),
    prefs_scope: "global",
    session_key: null,
    has_session_override: false,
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
let lastTelemetryRevision: string | null = null;
let telemetryReqSeq = 0;
let telemetryInFlight: Promise<void> | null = null;
let dashWindowFocused = typeof document.hasFocus === "function" ? document.hasFocus() : true;
let overviewSessionFilter = "";
let stickyOverviewPrimaryCallId: string | null = null;
const expandedPlanCallIds = new Set<string>();
const expandedStepsCallIds = new Set<string>();
let snapshot: TelemetrySnapshot | null = null;
let healthData: HealthPayload | null = null;
let quotaData: QuotaPayload | null = null;
let modelsData: ModelListPayload | null = null;
let threadsData: ThreadListPayload | null = null;
let systemLoaded = false;
let prefsData: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let domainProfiles: DomainProfilePayload[] = [];
let inspectedProfileId = "software_engineering";
let profileCreatorOpen = false;
let profileCreatorTemplate: ProfileCreatorTemplateStyle = "template_edit";
let profileCreatorBaseId = "software_engineering";
let profileCreatorNameDraft = "";
let profileCreatorSourceDraft = "";
let profileCreatorLaunching = false;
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
let dAccOpen = { model: false, exhausted: false, profiles: false, rules: false, pi: false };
let globalRulesData: GlobalRulesPayload | null = null;
let globalRulesLoading = false;
let globalRulesBusy = false;
let globalRulesError: string | null = null;
let globalRulesReqSeq = 0;
let piAgentData: PiAgentStatusPayload | null = null;
let piAgentLoading = false;
let piAgentBusy = false;
let piAgentError: string | null = null;
let piAgentReqSeq = 0;
let codexInstallBusy = false;
let codexInstallError: string | null = null;
let codexInstallReqSeq = 0;
let dEnginesData: EngineSummaryPayload[] = [];
let dEnginesRevision: number | null = null;
let dEngineTesting = false;
let dEngineTestResult: EngineTestResultPayload | null = null;
let dCustomEngineDraft: CustomEngineDraftState = createEmptyCustomEngineDraft();
let dSelectedAgentId = "codex";
let dAgentsFilter: AgentsFilterMode = "all";
let dAgentsPanel: AgentsPanelMode = "none";
let dAgentsEnvOpen = false;
let dAgentTestModel = "";
let dAgentModelDraft: AgentsModelCatalogDraft = createEmptyAgentsModelDraft();
let dAgentModelSaveTimer: number | null = null;
let dAgentSavedPulseTimer: number | null = null;
let dAgentQuickAdd: AgentsQuickAddState = createEmptyAgentsQuickAddState();
let dAgentsImport: AgentsImportState = createEmptyAgentsImportState();
let updateStatus: UpdateStatusPayload | null = null;
let checkingUpdate = false;
let applyingUpdate = false;
let confirmUpdateOpen = false;
let autoUpdateCheckedOnce = false;
let dashDismissedUpdateKey = "";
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

const phaseColor = resolvePhaseColor;
const phaseBadgeLabel = resolvePhaseBadgeLabel;
const phaseTitle = resolvePhaseTitle;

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
    ["agents", t("tabAgents"), ICONS.chip],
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
                aria-selected="${id === activeTab}">${icon}<span>${escapeHtml(label)}</span>${id === "accounts" ? `<span id="nav-accounts-alert"></span>` : ""}${id === "system" ? `<span id="nav-system-update-badge">${shouldShowUpdateReminder(updateStatus, dashDismissedUpdateKey || prefsData.dismissed_update_version) ? `<span class="pill pill-accent" style="padding:1px 6px;font-size:var(--fg-fs-xs);">${escapeHtml(t("updBadgeNew"))}</span>` : ""}</span>` : ""}</button>`,
                )
                .join("")}
            </div>
          </div>
          <div class="top-loader" id="top-loader" aria-hidden="true"></div>
        </header>

        <div class="error" id="telemetry-error" role="status"></div>
        <div id="dash-update-alert-host"></div>
        <div id="dash-agy-alert-host"></div>

        <div class="dashboard-tab" id="tab-overview" ${activeTab !== "overview" ? "hidden" : ""}>
          <section class="fg-shell orb-hero" id="orb-hero">
            <div class="orb-scope-bar" id="orb-scope-bar"></div>
            <div class="orb-hero-banner" id="orb-hero-banner" data-phase="idle" data-live="false">
              ${sessionWave}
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
            </div>
            <div id="orb-progress"></div>
            <div id="orb-steps"></div>
            <div class="orb-hero-foot mono tabular" id="orb-foot"></div>
          </section>
          <div id="live-overview"></div>
          <div id="overview-quota">${quotaData ? renderQuotaCard() : renderQuotaSkeleton()}</div>
          <div id="overview-kpis">${renderSkeletonKpis()}</div>
          <div class="bento">
            <div id="overview-chart"></div>
            <div id="overview-models"></div>
            <div id="overview-intel"></div>
            <div id="overview-health"></div>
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

        <div class="dashboard-tab" id="tab-agents" ${activeTab !== "agents" ? "hidden" : ""}></div>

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
  renderDashboardUpdateBanner();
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

function renderDashboardUpdateBanner(): void {
  const host = document.getElementById("dash-update-alert-host");
  const navBadge = document.getElementById("nav-system-update-badge");
  const dismissedKey = dashDismissedUpdateKey || prefsData.dismissed_update_version || "";
  const showReminder = shouldShowUpdateReminder(updateStatus, dismissedKey) && Boolean(updateStatus);
  if (navBadge) {
    setElementHtmlIfChanged(
      navBadge,
      showReminder
        ? `<span class="pill pill-accent" style="padding:1px 6px;font-size:var(--fg-fs-xs);">${escapeHtml(t("updBadgeNew"))}</span>`
        : "",
    );
  }
  if (!host) return;
  if (!showReminder || !updateStatus) {
    setElementHtmlIfChanged(host, "");
    return;
  }
  const st = updateStatus;
  const latestVer = (st.latest_version || "").trim().replace(/^v/i, "");
  const curVer = (st.current_version || APP_VERSION).trim().replace(/^v/i, "");
  const hasNewerVer = Boolean(latestVer && latestVer !== curVer);
  const title = hasNewerVer
    ? t("updBannerTitleVer", { ver: latestVer })
    : t("updBannerTitleCommits", { n: st.behind_count || 1 });
  const meta = hasNewerVer
    ? t("updBannerMetaVer", { cur: curVer, ver: latestVer })
    : t("updBannerMetaCommits", { cur: curVer, n: st.behind_count || 1 });
  const defaultReleasesUrl = `${GITHUB_REPO_URL}/releases`;
  const rawHref = st.release_url || defaultReleasesUrl;
  const safeHref = /^https:\/\//.test(rawHref) ? rawHref : defaultReleasesUrl;
  const primaryAction = st.can_fast_forward
    ? `<button type="button" class="btn btn-update-brand" id="dash-update-apply" ${applyingUpdate ? "disabled" : ""}>${ICONS.download}<span>${escapeHtml(applyingUpdate ? t("updUpdating") : t("updApplyBtn"))}</span></button>`
    : st.supported === false
      ? `<button type="button" class="btn btn-update-brand" data-open-url="${escapeHtml(safeHref)}">${ICONS.externalLink}<span>${escapeHtml(t("updReleaseLink"))}</span></button>`
      : "";
  const detailsBtn =
    activeTab !== "system"
      ? `<button type="button" class="btn btn-subtle" id="dash-update-details">${escapeHtml(t("updBannerViewDetails"))}</button>`
      : "";
  setElementHtmlIfChanged(
    host,
    `<div class="dash-update-alert" role="status">
      <div class="dash-update-main">
        <span class="dash-update-title"><span class="dash-update-dot" aria-hidden="true"></span><span>${escapeHtml(title)}</span></span>
        <span class="dash-update-meta mono tabular">${escapeHtml(meta)}</span>
      </div>
      <div class="dash-update-actions">
        ${primaryAction}
        ${detailsBtn}
        <button type="button" class="dash-update-close" id="dash-update-dismiss" title="${escapeHtml(t("updBannerDismissTitle"))}" aria-label="${escapeHtml(t("updBannerDismissTitle"))}">×</button>
      </div>
    </div>`,
  );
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
  return renderMiniRingSvg(remainingPct, toneColor, 28);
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
  const tone = resolveQuotaTone(raw);
  const resetText = formatResetLabel(win.resets_at, isWeekly);
  const lastResetText = formatWindowLastResetLabel(win.resets_at, win.window_minutes, isWeekly);
  return `
    <div class="quota-item">
      ${miniRingSvg(raw, tone.color)}
      <div class="quota-body">
        <div class="quota-top">
          <span class="quota-name">${escapeHtml(label)}</span>
          <span class="quota-rem ${tone.cls} mono tabular">${escapeHtml(t("quotaRemaining", { pct: formatQuotaPct(raw) }))}</span>
        </div>
        <div class="quota-bar"><div class="quota-fill ${tone.barCls}" style="width:${raw}%"></div></div>
        <div class="quota-foot mono tabular">
          <span>${escapeHtml(resetText)}</span>
          ${lastResetText ? `<span class="quota-last-reset">${escapeHtml(lastResetText)}</span>` : ""}
        </div>
      </div>
    </div>`;
}

function renderQuotaWindowsGrid(q: QuotaPayload): string {
  const entries: { win: QuotaWindow; fallback: string; isWeekly: boolean }[] = [];
  if (q.primary) {
    const isWeekly = typeof q.primary.window_minutes === "number" ? q.primary.window_minutes >= 1440 : false;
    entries.push({ win: q.primary, fallback: isWeekly ? t("quotaWeekly") : t("quota5h"), isWeekly });
  }
  if (q.secondary) {
    const isWeekly = typeof q.secondary.window_minutes === "number" ? q.secondary.window_minutes >= 1440 : true;
    entries.push({ win: q.secondary, fallback: isWeekly ? t("quotaWeekly") : t("quota5h"), isWeekly });
  }
  if (!entries.length) return "";
  return `<div class="quota-grid${entries.length === 1 ? " single" : ""}">${entries
    .map(({ win, fallback, isWeekly }) =>
      renderQuotaWindow(formatQuotaWindowTitle(win.window_minutes, fallback), win, isWeekly),
    )
    .join("")}</div>`;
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
  const creditExp = q.reset_credits_available ? formatResetCreditExpiry(q.reset_credits) : null;
  return `
    <section class="fg-shell section">
      <div class="section-head">
        <span class="section-title">${ICONS.gauge}<h2>${escapeHtml(t("quotaTitle"))}</h2></span>
        <div class="controls">
          <span class="pill pill-official">${SHIELD_SVG} ${escapeHtml(t("quotaSource", { plan }))}</span>
          <button type="button" class="btn btn-subtle" id="refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("quotaRefresh"))}</span></button>
        </div>
      </div>
      ${renderQuotaWindowsGrid(q)}
      ${credits ? `<div class="quota-meta"><span style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;"><span>${escapeHtml(credits)}</span>${creditExp ? `<span class="pill ${creditExp.dashTone} mono tabular" title="${escapeHtml(creditExp.fullTitle)}">${escapeHtml(creditExp.label)}</span>` : ""}</span><button type="button" class="btn btn-subtle" data-tab="orchestration">${escapeHtml(t("tabOrchestration"))} →</button></div>` : ""}
    </section>`;
}

function getOrchModelOptions(): { id: string; label: string }[] {
  const seen = new Set<string>();
  const opts: { id: string; label: string }[] = [];
  for (const m of modelsData?.models || []) {
    seen.add(m.id);
    opts.push({ id: m.id, label: m.id });
  }
  for (const fb of [prefsData.auto_primary_model, prefsData.auto_review_model, prefsData.manual_model, DEFAULT_CODEX_FALLBACK_MODEL, "gpt-6.2-sol", "gpt-6.2-astra"]) {
    if (fb && !seen.has(fb)) {
      seen.add(fb);
      opts.push({ id: fb, label: fb });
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
  if (dCustomEngineDraft.open) {
    dCustomEngineDraft = readCustomEngineDraftFromDom("d", dCustomEngineDraft);
  }
  const profSel = document.getElementById("d-default-profile") as HTMLSelectElement | null;
  if (profSel) draftPrefs.default_profile = normalizeDefaultProfile(profSel.value);
  const elChk = document.getElementById("d-elastic-enabled") as HTMLInputElement | null;
  if (elChk) draftPrefs.quota_elasticity = { ...normalizeQuotaElasticity(draftPrefs.quota_elasticity), enabled: elChk.checked };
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
  const codexBufferPct = Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5);
  const nextHtml = renderAccountPoolPanel(accountPoolData, prefsData.account_rotation_enabled !== false, accountBusy, "d", {
    activeQuota: quotaData,
    proactiveEarliestReset: prefsData.account_rotation_enabled !== false && codexBufferPct > 0,
    bufferPct: codexBufferPct,
    autoDetailsOpen: codexAutoDetailsOpen,
    warmupDetailsOpen: codexWarmupDetailsOpen,
    warmupDraft: warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup),
    warmupSaving,
    warmupRunning,
    error: accountPoolError,
    loading: accountPoolLoading,
  });
  setElementHtmlIfChanged(host, nextHtml);
}

function isOrchLeftDirty(): boolean {
  return false;
}

function isOrchRightDirty(): boolean {
  if (!prefsLoaded) return false;
  return JSON.stringify(draftPrefs.reset_credit_policy) !== JSON.stringify(prefsData.reset_credit_policy);
}

function setAgentsPanelMode(next: AgentsPanelMode): void {
  dAgentsPanel = next;
  dAgentQuickAdd.open = next === "add_ai";
  dAgentsImport.open = next === "import_export";
  if (next !== "import_export") {
    dAgentsImport.error = null;
    invalidateAgentsImportPreview(dAgentsImport);
  }
  if (next === "add_manual") {
    if (!dCustomEngineDraft.open) {
      dCustomEngineDraft = { ...createEmptyCustomEngineDraft(dEnginesRevision), open: true };
    }
  } else {
    dCustomEngineDraft = createEmptyCustomEngineDraft();
  }
}

function flushPendingDashboardModelSave(): void {
  if (dAgentModelSaveTimer !== null) {
    window.clearTimeout(dAgentModelSaveTimer);
    dAgentModelSaveTimer = null;
  }
  if (dAgentModelDraft.engineId && dAgentModelDraft.dirty && !dAgentModelDraft.saving) {
    const snap: AgentsModelCatalogDraft = {
      ...dAgentModelDraft,
      configuredModels: [...dAgentModelDraft.configuredModels],
      discoveredModels: [...dAgentModelDraft.discoveredModels],
      presetModels: [...dAgentModelDraft.presetModels],
      selectedModels: [...dAgentModelDraft.selectedModels],
    };
    void saveDashboardEngineModels(snap.engineId!, snap);
  }
}

function scheduleDashboardEngineModelsSave(engineId: string): void {
  dAgentModelDraft.dirty = true;
  dAgentModelDraft.saveError = null;
  dAgentModelDraft.savedPulse = false;
  if (dAgentSavedPulseTimer !== null) {
    window.clearTimeout(dAgentSavedPulseTimer);
    dAgentSavedPulseTimer = null;
  }
  if (dAgentModelSaveTimer !== null) {
    window.clearTimeout(dAgentModelSaveTimer);
  }
  dAgentModelSaveTimer = window.setTimeout(() => {
    dAgentModelSaveTimer = null;
    if (dAgentModelDraft.engineId === engineId && dAgentModelDraft.dirty) {
      void saveDashboardEngineModels(engineId);
    }
  }, 350);
}

function addManualModelsToDraft(engineId: string): boolean {
  const inp = document.getElementById("d-agent-model-manual-input") as HTMLInputElement | null;
  const raw = (inp ? inp.value : dAgentModelDraft.manualInput).trim();
  const added = parseModelListInput(raw);
  if (!added.length) return false;
  const prevSelected = getEffectiveDraftSelectedModels(dAgentModelDraft);
  dAgentModelDraft.configuredModels = Array.from(
    new Set([...dAgentModelDraft.configuredModels, ...added]),
  ).slice(0, 120);
  dAgentModelDraft.selectedModels = Array.from(
    new Set([...prevSelected, ...added]),
  ).slice(0, 120);
  dAgentModelDraft.manualInput = "";
  scheduleDashboardEngineModelsSave(engineId);
  renderAgentsTab();
  return true;
}

function renderAgentsTab(): void {
  const host = document.getElementById("tab-agents");
  if (!host) return;
  const activeEngine = normalizeExecutionEngine(prefsData.execution_engine);
  const selectedObj = dEnginesData.find((e) => e.id === dSelectedAgentId) || null;
  if (selectedObj && dAgentModelDraft.engineId !== selectedObj.id) {
    dAgentModelDraft = modelDraftFromEngine(selectedObj, dEnginesRevision);
  }
  const hubHtml = renderAgentsHubPage({
    scope: "dashboard",
    idPrefix: "d",
    engines: dEnginesData,
    activeEngineId: activeEngine,
    selectedEngineId: dSelectedAgentId,
    filter: dAgentsFilter,
    panelMode: dAgentsPanel,
    envAccordionOpen: dAgentsEnvOpen,
    statusKnown: Boolean(piAgentData || dEnginesData.length > 0),
    sidebarVisibility: normalizeSidebarEngineVisibility(prefsData.sidebar_engine_visibility),
    codexModelOptions: getOrchModelOptions(),
    piAgent: piAgentData,
    piAgentLoading,
    piAgentBusy,
    piAgentError,
    globalRules: globalRulesData,
    globalRulesLoading,
    globalRulesBusy,
    globalRulesError,
    engineTesting: dEngineTesting,
    engineTestResult: dEngineTestResult,
    testModelDraft: dAgentTestModel,
    modelDraft: dAgentModelDraft,
    quickAddState: dAgentQuickAdd,
    customEngineDraft: dCustomEngineDraft,
    importState: dAgentsImport,
    renderCodexRuntimeDetails: () =>
      renderCodexRuntimeDetailsPanel({
        data: piAgentData?.codex_runtime,
        loading: piAgentLoading,
        busy: codexInstallBusy,
        error: codexInstallError,
        globalRules: globalRulesData,
        globalRulesLoading,
        globalRulesBusy,
        globalRulesError,
      }),
    renderPiDetails: () =>
      renderPiAgentDetailsPanel({
        data: piAgentData,
        loading: piAgentLoading,
        busy: piAgentBusy,
        error: piAgentError,
      }),
  });
  host.innerHTML = `<section class="fg-shell section">${hubHtml}</section>`;
}

function renderActiveAgentsOrOrch(): void {
  if (activeTab === "agents") renderAgentsTab();
  if (activeTab === "orchestration") renderOrchestration();
}

function renderOrchestration(): void {
  const host = document.getElementById("tab-orchestration");
  if (!host) return;
  const opts = getOrchModelOptions();
  const credits = quotaData?.reset_credits_available ?? 0;
  const pol = draftPrefs.reset_credit_policy;
  const guardPct = Math.max(0, Math.min(50, Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5)));
  const rightDirty = isOrchRightDirty();
  const pendingCount = rightDirty ? 1 : 0;

  const intelStripHtml = renderLiveIntelStrip({
    prefs: draftPrefs,
    quota: quotaData,
    snapshot,
    domainProfiles,
  });

  const cockpitHtml = renderOrchestrationCockpit({
    scope: "dashboard",
    prefs: draftPrefs,
    savedPrefs: prefsData,
    quota: quotaData,
    modelOptions: opts,
    getSupportedEfforts: getOrchSupportedEfforts,
    domainProfiles,
    inspectedProfileId,
    profileCreatorOpen,
    profileCreatorTemplate,
    profileCreatorBaseId,
    profileCreatorNameDraft,
    profileCreatorSourceDraft,
    profileCreatorLaunching,
    snapshot,
    accordions: dAccOpen,
    includeQuotaPolicies: false,
    globalRules: globalRulesData,
    globalRulesLoading,
    globalRulesBusy,
    globalRulesError,
    piAgent: piAgentData,
    piAgentLoading,
    piAgentBusy,
    piAgentError,
    engines: dEnginesData,
    engineTesting: dEngineTesting,
    engineTestResult: dEngineTestResult,
    customEngineDraft: dCustomEngineDraft,
  });

  const rightElasticityHtml = renderElasticityControl("dashboard", draftPrefs);
  const rightExhaustedAccordionHtml = renderExhaustedAccordion({
    scope: "dashboard",
    prefs: draftPrefs,
    open: dAccOpen.exhausted,
  });

  pendingRedeemKey = loadPendingRedeemKey();
  const activeAcc = accountPoolData?.accounts?.find((a) => a.is_active) || accountPoolData?.accounts?.[0] || null;
  const accLabel = (activeAcc?.id === "default" && activeAcc?.email) || activeAcc?.email || activeAcc?.label || accountPoolData?.active_account_label || "";

  const stickySaveHtml =
    pendingCount > 0
      ? `<div class="fg-sticky-bar" role="region" aria-label="${escapeHtml(t("orchUnsavedBadge"))}">
          <span class="fg-sticky-label"><span class="dot dot-pulse"></span>${escapeHtml(t("intelStickyUnsaved", { n: pendingCount }))}</span>
          <div class="fg-sticky-actions">
            <button type="button" class="btn btn-subtle" id="d-discard-all-details">${escapeHtml(t("orchDiscardBtn"))}</button>
            <button type="button" class="btn btn-primary" id="d-save-all-details" ${prefsLoading || prefsLoadFailed ? "disabled" : ""}>${escapeHtml(t("sbSaveGlobalPolicy"))}</button>
          </div>
        </div>`
      : "";

  host.innerHTML = `<div class="orch-stack">
    ${intelStripHtml}
    <div class="orch-grid">
      <section class="fg-shell section">
        <div class="section-head">
          <span class="section-title">${ICONS.layers}<h2>${escapeHtml(t("sbMonitorGlobalTitle"))}</h2></span>
          <span class="pill pill-ok">${escapeHtml(t("dashGlobalDefaultBadge"))}</span>
        </div>
        ${cockpitHtml}
      </section>

      <section class="fg-shell section">
        <div class="section-head">
          <span class="section-title">${ICONS.gauge}<h2>${escapeHtml(t("orchRightQuotaTitle"))}</h2></span>
          <div class="controls">
            ${accLabel ? `<span class="pill pill-official">${escapeHtml(accLabel)}</span>` : ""}
            <button type="button" class="btn btn-subtle" id="refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("quotaRefresh"))}</span></button>
          </div>
        </div>
        ${
          quotaData?.available
            ? renderQuotaWindowsGrid(quotaData)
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
          <div class="controls">
            <span class="pill ${credits > 0 ? "pill-run" : "pill-info"} mono tabular">${escapeHtml(t("quotaCredits", { n: credits }))}</span>
            ${(() => {
              const exp = formatResetCreditExpiry(quotaData?.reset_credits);
              return exp
                ? `<span class="pill ${exp.dashTone} mono tabular" title="${escapeHtml(exp.fullTitle)}">${escapeHtml(exp.label)}</span>`
                : "";
            })()}
            <span class="pill pill-info mono tabular">≤ ${guardPct}%</span>
          </div>
          <button type="button" class="btn btn-subtle" id="d-open-redeem" ${(credits <= 0 && !pendingRedeemKey) || redeemingCredit ? "disabled" : ""}>
            <span>${escapeHtml(redeemingCredit ? t("sbUsingCredit") : t("sbUseResetCredit"))}</span>
          </button>
        </div>
        ${
          (quotaData?.reset_credits || []).filter((c) => c.status === "available" || c.status === "unknown").length >= 2
            ? `<div class="orch-field">
                <label for="d-credit-select">${escapeHtml(t("sbCreditSelectCard"))}</label>
                <select id="d-credit-select" class="orch-select fg-select-styled">
                  <option value="" ${!selectedCreditId ? "selected" : ""}>${escapeHtml(t("sbCreditAutoSelect"))}</option>
                  ${(quotaData?.reset_credits || [])
                    .filter((c) => c.status === "available" || c.status === "unknown")
                    .map((c, idx) => {
                      const base = c.title || `${c.reset_type} #${idx + 1} (${c.id.slice(0, 8)})`;
                      const exp =
                        typeof c.expires_at === "number" && Number.isFinite(c.expires_at) && c.expires_at > 0
                          ? ` · ${t("quotaCreditExpiresShort", { at: formatCompactMonthDayTime(c.expires_at) })}`
                          : "";
                      return `<option value="${escapeHtml(c.id)}" ${selectedCreditId === c.id ? "selected" : ""}>${escapeHtml(base + exp)}</option>`;
                    })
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
                <button type="button" class="btn btn-subtle" id="d-clear-pending-redeem">${escapeHtml(t("sbCreditClearPending"))}</button>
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
        ${rightElasticityHtml}
        <div class="cockpit-accordions">
          ${rightExhaustedAccordionHtml}
          <section class="fg-accordion ${dAutoCreditDetailsOpen ? "is-open" : ""} ${rightDirty ? "is-dirty" : ""}">
          <div class="fg-acc-head">
            <div class="fg-acc-head-left">
              <span class="fg-acc-title">${escapeHtml(t("sbAutoCreditTitle"))}</span>
              <span class="pill ${pol.allow_model_auto_use ? "pill-ok" : ""}">${escapeHtml(pol.allow_model_auto_use ? t("codexWarmupOn") : t("codexWarmupOff"))}</span>
            </div>
            <div class="fg-acc-head-right">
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
              ? `<div class="fg-acc-body">
                  <p class="cockpit-micro-desc">${escapeHtml(t("sbAutoCreditEnable"))}</p>
                  ${
                    pol.allow_model_auto_use
                      ? `<div class="cockpit-inline-num">
                          <label for="d-cond-reserve">${escapeHtml(t("sbCondReserve"))}</label>
                          <input id="d-cond-reserve" class="orch-input mono tabular" type="number" min="0" max="20" step="1" value="${pol.min_reset_credits_reserve}" />
                        </div>
                        <p class="cockpit-micro-desc">${escapeHtml(t("sbAutoCreditOrHint"))}</p>
                        ${renderResetScenarioBuilder(pol.scenarios, "d")}`
                      : ""
                  }
                </div>`
              : ""
          }
        </section>
        <section class="fg-accordion ${dTiboDetailsOpen ? "is-open" : ""}">
          <div class="fg-acc-head">
            <div class="fg-acc-head-left">
              <span class="fg-acc-title">${ICONS.bell}<span>${escapeHtml(t("tiboMonitorTitle"))}</span></span>
              ${draftPrefs.tibo_monitor_enabled !== false ? `${renderTiboSaysBadge(tiboData)}${renderTiboLastResetBadge(tiboData)}` : `<span class="pill">${escapeHtml(t("codexWarmupOff"))}</span>`}
            </div>
            <div class="fg-acc-head-right">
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
              ? `<div class="fg-acc-body">
                  ${
                    draftPrefs.tibo_monitor_enabled !== false
                      ? `${renderTiboInsightsCard(tiboData)}
                        ${
                          tiboData?.checked_at
                            ? `<p class="cockpit-micro-desc">${escapeHtml(t("tiboLastChecked", { time: formatRelativeAge(tiboData.checked_at) || "0s" }))} · ${escapeHtml(
                                tiboData.active_plan?.scheduled_at && tiboData.active_plan.scheduled_at > Date.now() / 1000
                                  ? t("tiboAlertTag")
                                  : tiboData.inferred_reset
                                    ? t("tiboInferredAlertTag")
                                    : tiboData.unconfirmed_plan
                                      ? t("tiboUnconfirmedNotice")
                                      : tiboData.tease_signal
                                        ? t("tiboTeasedNotice")
                                        : tiboData.ok
                                        ? tiboData.scanned_recent_count
                                          ? t("tiboScannedNoAlert", { n: tiboData.scanned_recent_count })
                                          : t("tiboNoAlert")
                                        : t("tiboFetchFailed")
                              )}</p>`
                            : ""
                        }
                        <div class="controls">
                          <button type="button" class="btn btn-subtle" id="d-tibo-check-now" ${tiboChecking ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("tiboCheckNow"))}</span></button>
                          <button type="button" class="btn btn-subtle" data-open-url="https://x.com/thsottiaux">${ICONS.externalLink}<span>${escapeHtml(t("tiboVisitProfile"))}</span></button>
                        </div>`
                      : `<p class="cockpit-micro-desc">${escapeHtml(t("tiboMonitorEnable"))}</p>`
                  }
                </div>`
              : ""
          }
        </section>
        </div>
      </section>
    </div>
    ${stickySaveHtml}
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
  if (compact && h) {
    if (h.configured_default_model) {
      const modelMeta = h.model_count
        ? `${h.configured_default_model} · ${t("healthModelsUnit", { n: h.model_count })}`
        : h.configured_default_model;
      rows.push([t("healthDefaultModel"), modelMeta, true]);
    }
    rows.push([t("healthPython"), `Python ${h.python_version || "—"} · v${h.server_version || "2.2.0"}`, true]);
  }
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
      ${
        !compact
          ? `<label class="orch-check" style="margin-top:10px;">
              <input type="checkbox" id="d-slim-codex-runtime" ${prefsData.slim_codex_runtime !== false ? "checked" : ""}/>
              <span>${escapeHtml(t("healthSlimRuntimeLabel"))}</span>
            </label>`
          : ""
      }
    </div>`;
}

function renderLive(calls: TelemetryRecord[]): string {
  if (!calls.length) return "";
  return `<section class="fg-shell section">
    <h2>${escapeHtml(t("liveTitle"))}</h2>
    <div class="live-list">${calls
      .map((call) => {
        const callPhase = resolveOrbPhase(true, call.status, call.steps, call.current_stage);
        const callTone = phaseColor(callPhase);
        const promptDisp = formatDisplayPrompt(call);
        return `
      <article class="call">
        <div class="call-head">
          <div class="controls">
            <span class="pill pill-run"><span class="dot dot-pulse"></span>${escapeHtml(formatPublicToolName(call.tool))}</span>
            ${renderTaskRoleChip(call)}
            ${renderModelBadge(call.model)}${renderEffortPips(call.reasoning_effort)}
            ${renderCompactPlanBadge(call)}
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
        ${promptDisp.text ? `<p title="${escapeHtml(promptDisp.tooltip)}">${escapeHtml(promptDisp.text)}</p>` : ""}
        ${renderCallProgressBlock(call, { isRunning: true, tone: callTone, planExpanded: false, compact: true, showTokensInline: true })}
        ${call.steps?.length ? renderCallStepsBlock(call, { isRunning: true, tone: callTone, defaultVisible: 4, allowToggle: false, showHeader: true, order: "asc", compactRows: true, useNativeTitle: true }) : ""}
      </article>`;
      })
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
  const primary =
    (stickyOverviewPrimaryCallId
      ? scopedActive.find((c) => c.call_id === stickyOverviewPrimaryCallId)
      : undefined) || scopedActive[0];
  stickyOverviewPrimaryCallId = primary?.call_id || null;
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
    primary ? primary.current_stage : lastHistory?.current_stage,
  );
  const tone = phaseColor(phase);
  activeOrbPhase = phase;
  orbInstance?.setState(phase);

  const heroEl = document.getElementById("orb-hero");
  heroEl?.classList.toggle("fg-live-glow", Boolean(primary));
  const heroBannerEl = document.getElementById("orb-hero-banner");
  if (heroBannerEl) {
    heroBannerEl.dataset.phase = phase;
    heroBannerEl.dataset.live = String(Boolean(primary));
  }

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
    setElementHtmlIfChanged(
      scopeBarEl,
      `<div class="orb-scope-chips">${chipsHtml}</div><span class="orb-scope-hint mono">${escapeHtml(t("orbScopeZeroToken"))}</span>`,
    );
  }

  const scopedTotal = scopedActive.length + scopedHistory.length;
  const nowDate = new Date();
  const localToday = `${nowDate.getFullYear()}-${String(nowDate.getMonth() + 1).padStart(2, "0")}-${String(nowDate.getDate()).padStart(2, "0")}`;
  const todayStr = stats.daily_7d?.[stats.daily_7d.length - 1]?.date || localToday;
  const scopedToday = [...scopedActive, ...scopedHistory].filter((r) => r.date === todayStr).length;
  const scopedTokens = [...scopedActive, ...scopedHistory].reduce(
    (sum, r) => sum + (r.token_usage_scope === "thread" ? 0 : (r.token_usage?.total_tokens || 0)),
    0,
  );
  const scopedCompleted = scopedHistory.filter((r) => r.status === "completed").length;
  const scopedSuccessRate = scopedHistory.length ? Math.round((100 * scopedCompleted) / scopedHistory.length) : 100;

  const primaryJobId = primary?.job_id || "";
  const primaryCancelling = Boolean(primaryJobId && cancellingJobIds.has(primaryJobId));
  const primaryPlanExpanded = primary ? expandedPlanCallIds.has(primary.call_id) : false;
  const primaryStepsExpanded = primary ? expandedStepsCallIds.has(primary.call_id) : false;
  const heroSig = JSON.stringify([
    overviewSessionFilter,
    phase,
    primary?.call_id || lastHistory?.call_id || "none",
    primaryJobId,
    primaryCancelling,
    computeProgressSignature(primary || lastHistory),
    primaryPlanExpanded,
    primaryStepsExpanded,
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
    setElementHtmlIfChanged(
      actionsEl,
      primary && primaryJobId
        ? `<button type="button" class="btn btn-danger" data-cancel="${escapeHtml(primaryJobId)}" ${primaryCancelling ? "disabled" : ""} style="height:22px;padding:0 8px;font-size:var(--fg-fs-xs);">${escapeHtml(primaryCancelling ? t("cancelling") : t("cancel"))}</button>`
        : "",
    );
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
    const elapsed = formatDuration(primary.elapsed_ms);
    if (titleEl) {
      setElementHtmlIfChanged(
        titleEl,
        `<span data-orb-clock="${escapeHtml(primary.call_id)}">${escapeHtml(phaseTitle(phase, elapsed))}</span>`,
      );
    }
    const planTotal = typeof primary.plan_total === "number" ? primary.plan_total : (primary.plan?.length || 0);
    const planDone = typeof primary.plan_done === "number" ? primary.plan_done : 0;
    const actionCount = resolveHonestActionCount(primary);
    if (pctEl) {
      const rightSummary =
        planTotal > 0
          ? `${planDone}/${planTotal} · ${Math.round((100 * Math.min(planTotal, planDone)) / planTotal)}%`
          : actionCount > 0
            ? t("sbStepsCount", { n: actionCount })
            : "";
      pctEl.textContent = [primary.model || "codex", rightSummary].filter(Boolean).join(" · ");
    }
    if (subEl) {
      const promptDisp = formatDisplayPrompt(primary);
      subEl.textContent = promptDisp.text || shortCwd(primary.cwd);
      subEl.title = promptDisp.tooltip || primary.cwd || "";
    }

    if (progEl) {
      setElementHtmlIfChanged(
        progEl,
        renderCallProgressBlock(primary, {
          isRunning: true,
          tone,
          planExpanded: primaryPlanExpanded,
          showTokensInline: true,
        }),
      );
    }

    if (stepsEl) {
      setElementHtmlIfChanged(
        stepsEl,
        renderCallStepsBlock(primary, {
          isRunning: true,
          tone,
          defaultVisible: 5,
          expanded: primaryStepsExpanded,
          allowToggle: true,
          showHeader: true,
          order: "asc",
          compactRows: true,
          useNativeTitle: true,
        }),
      );
    }
  } else {
    if (titleEl) titleEl.textContent = phaseTitle(phase, "");
    if (pctEl) pctEl.textContent = hasAnyCalls ? `${successRate}%` : "";
    if (subEl) {
      const histDisp = lastHistory ? formatDisplayPrompt(lastHistory) : { text: "", tooltip: "" };
      subEl.textContent = histDisp.text || t("orbIdleSub");
      subEl.title = histDisp.tooltip || "";
    }
    if (progEl) {
      const tickCount = 14;
      setElementHtmlIfChanged(
        progEl,
        `<div class="dot-progress">
        <div class="dot-pill" style="width:${hasAnyCalls ? Math.max(14, Math.round(successRate * 0.36)) : 14}%;background:${tone};"></div>
        <div class="dot-ticks">${Array.from({ length: tickCount }, () => '<span class="dot-tick"></span>').join("")}</div>
      </div>`,
      );
    }
    if (stepsEl) setElementHtmlIfChanged(stepsEl, "");
  }

  if (footEl) {
    setElementHtmlIfChanged(
      footEl,
      overviewSessionFilter
        ? `<span>${escapeHtml(t("orbSessionFooterCalls", { total: scopedTotal, today: scopedToday }))}</span><span>${escapeHtml(t("orbSessionFooterTokens", { tokens: formatTokens(scopedTokens) }))}</span>`
        : `<span>${escapeHtml(t("orbCallsFooter", { total: stats.total_calls, today: stats.today_calls }))}</span><span>${escapeHtml(t("orbDurationFooter", { avg: formatDuration(stats.avg_duration_ms) }))}</span>`,
    );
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

  const scopedForLive = overviewSessionFilter
    ? active_calls.filter((c) => (c.session_key || "").trim() === overviewSessionFilter)
    : active_calls;
  const extraCalls = stickyOverviewPrimaryCallId
    ? scopedForLive.filter((c) => c.call_id !== stickyOverviewPrimaryCallId)
    : scopedForLive.slice(1);
  setHtmlIfChanged(
    "live-overview",
    JSON.stringify(extraCalls.map((c) => [c.call_id, computeProgressSignature(c), cancellingJobIds.has(c.job_id || "")])),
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

  setHtmlIfChanged(
    "overview-intel",
    JSON.stringify([stats.quality_summary, stats.by_profile, snapshot.active_waves]),
    renderOverviewIntelligenceCard(snapshot),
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
    pageItems.map((r) => [r.call_id, r.status, expandedCallIds.has(r.call_id), expandedPlanCallIds.has(r.call_id)]),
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
        const histPromptDisp = formatDisplayPrompt(rec);
        const histTone = phaseColor(resolveOrbPhase(false, rec.status, rec.steps, rec.current_stage));
        const histHasProgress = Boolean((rec.plan_total && rec.plan_total > 0) || rec.plan?.length || rec.activity_stats?.total_actions);
        return `
        <details class="hist-row" data-call-id="${escapeHtml(rec.call_id)}" ${open ? "open" : ""}>
          <summary>
            <div class="call-head">
              <div class="controls">
                <span class="pill ${pillCls}"><span class="dot"></span>${escapeHtml(formatPublicToolName(rec.tool))}</span>
                ${renderPiEngineBadge(rec.engine)}
                ${renderCodexAccountBadge(rec.account_id, rec.binding_mode)}
                ${stateTag}
                ${renderCompactPlanBadge(rec)}
                ${renderTrackBadge(rec.execution_track, rec.track_reasons)}
                ${renderModelBadge(rec.model)}
                ${renderEffortPips(rec.reasoning_effort)}
              </div>
              <div class="controls mono tabular call-meta">
                <span>${escapeHtml(formatClockTime(rec.timestamp))}</span>
                <span>${formatDuration(rec.duration_ms)}</span>
                ${rec.token_usage ? `<span>${escapeHtml(formatTokensWithScope(rec.token_usage, rec.token_usage_scope) || formatTokens(rec.token_usage.total_tokens))}</span>` : ""}
              </div>
            </div>
            ${histPromptDisp.text ? `<p class="muted hist-preview" title="${escapeHtml(histPromptDisp.tooltip)}">${escapeHtml(histPromptDisp.text)}</p>` : ""}
          </summary>
          <div class="hist-body">
            ${histHasProgress ? renderCallProgressBlock(rec, { isRunning: false, tone: histTone, planExpanded: expandedPlanCallIds.has(rec.call_id) }) : ""}
            ${rec.steps?.length ? renderCallStepsBlock(rec, { isRunning: false, tone: histTone, defaultVisible: 10, expanded: true, allowToggle: false, showHeader: true, order: "asc" }) : ""}
            ${rec.changed_files?.length ? renderFileChips(rec.changed_files, rec.changed_files_total) : ""}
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
    const versionMeta = [
      updateStatus.current_version ? `v${updateStatus.current_version}` : "",
      updateStatus.latest_version && updateStatus.latest_version !== updateStatus.current_version
        ? `→ v${updateStatus.latest_version}`
        : "",
      updateStatus.published_at || "",
    ]
      .filter(Boolean)
      .join(" · ");
    const defaultReleasesUrl = `${GITHUB_REPO_URL}/releases`;
    const releaseHref = updateStatus.release_url || defaultReleasesUrl;
    const safeHref = /^https:\/\//.test(releaseHref) ? releaseHref : defaultReleasesUrl;

    let pill = "";
    let message = "";
    if (updateStatus.reason === "git_not_found") {
      if (updateStatus.ok && updateStatus.has_update && updateStatus.latest_version) {
        pill = `<span class="pill pill-accent">${escapeHtml(t("updReleaseAvailable", { ver: updateStatus.latest_version }))}</span>`;
      } else {
        pill = `<span class="pill pill-err">${escapeHtml(t("updBadgeGitMissing"))}</span>`;
      }
      message = `<p class="notice" style="margin-top:8px;">${escapeHtml(t("updGitNotFound"))}</p>`;
    } else if (updateStatus.reason === "git_error") {
      const errText = (updateStatus.error || "").slice(0, 180);
      pill = `<span class="pill pill-err">${escapeHtml(t("updBadgeGitError"))}</span>`;
      message = `<p class="notice" style="color:var(--fg-warn);margin-top:8px;">${escapeHtml(t("updGitError", { err: errText }))}</p>`;
    } else if (updateStatus.ok && updateStatus.has_update && updateStatus.latest_version) {
      pill = `<span class="pill pill-accent">${escapeHtml(t("updReleaseAvailable", { ver: updateStatus.latest_version }))}</span>`;
      message = `<p class="notice" style="margin-top:8px;">${escapeHtml(t("updNotGitHint"))}</p>`;
    } else if (updateStatus.ok) {
      pill = `<span class="pill pill-ok">${escapeHtml(t("updUpToDate"))}</span>`;
      message = `<p class="notice" style="margin-top:8px;">${escapeHtml(t("updNotGitHint"))}</p>`;
    } else {
      pill = `<span class="pill">${escapeHtml(t("updBadgeNotGit"))}</span>`;
      const relErr = updateStatus.error ? `<p class="notice" style="color:var(--fg-warn);margin-top:4px;">${escapeHtml(t("updReleaseCheckFailed", { err: updateStatus.error.slice(0, 90) }))}</p>` : "";
      message = `<p class="notice" style="margin-top:8px;">${escapeHtml(t("updNotGit"))}</p><p class="notice" style="margin-top:4px;">${escapeHtml(t("updNotGitHint"))}</p>${relErr}`;
    }

    const releaseBtn =
      updateStatus.reason === "not_git_repo" || updateStatus.reason === "git_not_found"
        ? `<div class="controls" style="margin-top:10px;"><button type="button" class="btn" data-open-url="${escapeHtml(safeHref)}">${ICONS.externalLink}<span>${escapeHtml(t("updReleaseLink"))}</span></button></div>`
        : "";

    return `<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">
      <span class="mono muted" style="font-size:12px;">${escapeHtml(versionMeta || "non-git")}</span>
      ${pill}
    </div>${message}${releaseBtn}${autoToggleHtml}`;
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
  setHtmlIfChanged("system-health", JSON.stringify({ h: healthData, slim: prefsData.slim_codex_runtime !== false }), renderHealthCard(false));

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
              ${renderCodexAccountBadge(th.account_id)}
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
  if (activeTab === "accounts") {
    renderDashboardCodexAccounts();
  }
  if (activeTab === "agents") renderAgentsTab();
  if (activeTab === "orchestration") renderOrchestration();
  renderTimeline();
  renderSystem();
}

function setError(message: string): void {
  const el = document.getElementById("telemetry-error");
  if (el) el.textContent = message;
}

async function fetchTelemetry(force = false): Promise<void> {
  if (!force && telemetryInFlight) {
    return telemetryInFlight;
  }
  const reqSeq = ++telemetryReqSeq;
  const task = (async () => {
    try {
      const prevActiveCount = snapshot?.active_calls?.length ?? 0;
      const args: Record<string, unknown> = { limit: 120 };
      if (!force && lastTelemetryRevision && snapshot) {
        args.revision = lastTelemetryRevision;
      }
      const res = await app.callServerTool({ name: MCP_TOOLS.APP_GET_TELEMETRY, arguments: args });
      if (dashTornDown || reqSeq !== telemetryReqSeq) return;
      const rawData = extractStructuredPayload<TelemetrySnapshot>(res);
      if (rawData) {
        if (rawData.unchanged === true) {
          if (typeof rawData.revision === "string" && rawData.revision) {
            lastTelemetryRevision = rawData.revision;
          }
          setError("");
          return;
        }
        const data = normalizeTelemetrySnapshot(rawData);
        lastTelemetryRevision = typeof data.revision === "string" && data.revision ? data.revision : null;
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
      if (!dashTornDown && reqSeq === telemetryReqSeq) {
        setError(String(err));
      }
    }
  })();
  telemetryInFlight = task;
  try {
    await task;
  } finally {
    if (telemetryInFlight === task) {
      telemetryInFlight = null;
    }
  }
}

async function fetchHealth(): Promise<void> {
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_HEALTH, arguments: {} });
    const data = extractStructuredPayload<HealthPayload>(res);
    if (data) {
      healthData = data;
      setHtmlIfChanged("overview-health", JSON.stringify(healthData), renderHealthCard(true));
      setHtmlIfChanged("system-health", JSON.stringify({ h: healthData, slim: prefsData.slim_codex_runtime !== false }), renderHealthCard(false));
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

async function switchDashboardTab(nextTab: Tab): Promise<void> {
  if (activeTab === "agents" && nextTab !== "agents") {
    flushPendingDashboardModelSave();
  }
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
  if (activeTab === "agents") {
    renderAgentsTab();
    if (!modelsData) void fetchSystem().then(() => renderActiveAgentsOrOrch());
    void fetchDashboardPiAgentStatus();
    void fetchDashboardGlobalRules();
  }
  if (activeTab === "orchestration") {
    draftPrefs = structuredClone(prefsData);
    renderOrchestration();
    if (!modelsData) void fetchSystem().then(() => renderOrchestration());
    void fetchPrefs();
    void fetchDomainProfiles();
    void fetchDashboardPiAgentStatus();
    if (prefsData.tibo_monitor_enabled !== false) void fetchDashboardTiboStatus(false);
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
    const nextAllow = !draftPrefs.reset_credit_policy.allow_model_auto_use;
    draftPrefs.reset_credit_policy.allow_model_auto_use = nextAllow;
    renderOrchestration();
    void saveDashboardPrefs(
      {
        reset_credit_policy: {
          ...draftPrefs.reset_credit_policy,
          allow_model_auto_use: nextAllow,
        },
      },
      { accountOnly: true, toastOnSuccess: t("intelInstantSaved") },
    );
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
    const nextTibo = !(draftPrefs.tibo_monitor_enabled !== false);
    draftPrefs.tibo_monitor_enabled = nextTibo;
    renderOrchestration();
    void saveDashboardPrefs(
      { tibo_monitor_enabled: nextTibo },
      { accountOnly: true, toastOnSuccess: t("intelInstantSaved") },
    );
    return;
  }
  if (button.dataset.accToggle) {
    const k = button.dataset.accToggle as "model" | "exhausted" | "profiles" | "rules" | "pi";
    syncOrchDraftFromDom();
    if (k === "model" || k === "exhausted" || k === "profiles" || k === "rules" || k === "pi") {
      dAccOpen[k] = !dAccOpen[k];
      renderOrchestration();
      if (k === "pi" && dAccOpen.pi && !piAgentData && !piAgentLoading) {
        void fetchDashboardPiAgentStatus();
      }
      if (k === "rules" && dAccOpen.rules && !globalRulesData && !globalRulesLoading) {
        void fetchDashboardGlobalRules();
      }
    }
    return;
  }
  if (button.dataset.codexRuntimeAction === "open_accounts") {
    activeTab = "accounts";
    accountsSubTab = "codex";
    renderShell();
    renderDashboardCodexAccounts();
    void fetchDashboardAccountPool();
    return;
  }
  if (button.dataset.codexRuntimeAction === "install") {
    void runDashboardCodexRuntimeAction("setup_codex");
    return;
  }
  if (button.dataset.codexRuntimeAction === "remove_managed") {
    const ok = await confirmDialog({
      title: t("codexRtRemoveConfirmTitle"),
      message: t("codexRtRemoveConfirmMsg"),
      confirmLabel: t("codexRtBtnRemoveManaged"),
      cancelLabel: t("engBtnCancel"),
      tone: "danger",
    });
    if (ok) void runDashboardCodexRuntimeAction("remove_managed_codex");
    return;
  }
  if (button.dataset.codexRuntimeAction === "copy_install") {
    const cmd = piAgentData?.codex_runtime?.install_command || "npm install -g @openai/codex";
    await copyWithFeedback(cmd, cmd, t("codexRtToastCopiedCmd"));
    return;
  }
  if (button.dataset.piAction) {
    const act = button.dataset.piAction as "setup_and_use" | "reinstall" | "sync_auth" | "remove_managed" | "refresh";
    if (act === "refresh") {
      void fetchDashboardPiAgentStatus();
      void fetchDashboardGlobalRules();
    } else {
      void runDashboardPiAgentAction(act);
    }
    return;
  }
  if (button.hasAttribute("data-open-agents-page")) {
    flushPendingDashboardModelSave();
    activeTab = "agents";
    dSelectedAgentId = normalizeExecutionEngine(draftPrefs.execution_engine);
    const found = dEnginesData.find((e) => e.id === dSelectedAgentId);
    dAgentModelDraft = found ? modelDraftFromEngine(found, dEnginesRevision) : createEmptyAgentsModelDraft();
    dAgentTestModel = "";
    dAgentsEnvOpen = false;
    renderShell();
    if (!modelsData) void fetchSystem().then(() => renderActiveAgentsOrOrch());
    void fetchDashboardPiAgentStatus();
    void fetchDashboardGlobalRules();
    return;
  }
  if (button.dataset.agentSelect) {
    flushPendingDashboardModelSave();
    dSelectedAgentId = button.dataset.agentSelect;
    const found = dEnginesData.find((e) => e.id === dSelectedAgentId);
    dAgentModelDraft = found ? modelDraftFromEngine(found, dEnginesRevision) : createEmptyAgentsModelDraft();
    dAgentTestModel = "";
    dAgentsEnvOpen = false;
    renderAgentsTab();
    return;
  }
  if (button.dataset.agentsFilter) {
    const f = button.dataset.agentsFilter;
    if (f === "all" || f === "ready" || f === "custom") {
      dAgentsFilter = f;
      renderAgentsTab();
    }
    return;
  }
  if (button.dataset.agentsPanelOpen) {
    const mode = button.dataset.agentsPanelOpen as AgentsPanelMode;
    const insideSheet = Boolean(button.closest(".agents-sheet"));
    if (mode === "add_ai" || mode === "add_manual" || mode === "import_export") {
      if (!insideSheet && dAgentsPanel === mode) {
        setAgentsPanelMode("none");
      } else {
        setAgentsPanelMode(mode);
      }
      renderAgentsTab();
    }
    return;
  }
  if (button.hasAttribute("data-agents-panel-close")) {
    setAgentsPanelMode("none");
    renderAgentsTab();
    return;
  }
  if (button.hasAttribute("data-agents-env-toggle")) {
    dAgentsEnvOpen = !dAgentsEnvOpen;
    renderAgentsTab();
    return;
  }
  if (button.dataset.agentSetDefault) {
    const nextEngine = normalizeExecutionEngine(button.dataset.agentSetDefault);
    const targetEng = dEnginesData.find((e) => e.id === nextEngine);
    if (targetEng && !targetEng.enabled) return;
    if (nextEngine === "pi" && !piAgentData?.ready) {
      showToast(t("piToastNotReady"));
      return;
    }
    if (nextEngine !== "codex" && nextEngine !== "pi" && targetEng && !targetEng.ready) {
      showToast(t("engToastNotReady", { name: engineDisplayLabel(nextEngine, dEnginesData) }));
      return;
    }
    const prevEngine = normalizeExecutionEngine(prefsData.execution_engine);
    const patch: Record<string, unknown> = { execution_engine: nextEngine };
    if (nextEngine !== prevEngine) {
      const curMap = { ...normalizeStageBindings(draftPrefs.stage_bindings) };
      const clearPatch: Record<string, null> = {};
      for (const stg of ["plan", "execute", "review"] as const) {
        if (curMap[stg] && !curMap[stg]?.engine_id) {
          delete curMap[stg];
          clearPatch[stg] = null;
        }
      }
      if (Object.keys(clearPatch).length > 0) {
        draftPrefs.stage_bindings = curMap;
        prefsData.stage_bindings = curMap;
        patch.stage_bindings = clearPatch;
      }
    }
    prefsData.execution_engine = nextEngine;
    draftPrefs.execution_engine = nextEngine;
    renderAgentsTab();
    void saveDashboardPrefs(patch, {
      toastOnSuccess: t("engToastSwitched", { name: engineDisplayLabel(nextEngine, dEnginesData) }),
    });
    return;
  }
  if (button.dataset.agentSidebarToggle) {
    const eid = button.dataset.agentSidebarToggle.trim().toLowerCase();
    const catalog = resolveEngineCatalog(dEnginesData, normalizeExecutionEngine(prefsData.execution_engine));
    const curVis = normalizeSidebarEngineVisibility(prefsData.sidebar_engine_visibility);
    const currentVisibleIds = catalog
      .filter((e) => isEngineVisibleInSidebar(e.id, curVis))
      .map((e) => e.id);
    const nextSet = new Set(currentVisibleIds);
    if (nextSet.has(eid)) nextSet.delete(eid);
    else nextSet.add(eid);
    const orderedIds = catalog.map((e) => e.id).filter((id) => nextSet.has(id));
    const nextVis = { mode: "selected" as const, ids: orderedIds };
    prefsData.sidebar_engine_visibility = nextVis;
    draftPrefs.sidebar_engine_visibility = nextVis;
    renderAgentsTab();
    void saveDashboardPrefs(
      { sidebar_engine_visibility: nextVis },
      { toastOnSuccess: t("agentsSidebarVisSavedToast") },
    );
    return;
  }
  if (button.dataset.agentQuickChip) {
    const chip = button.dataset.agentQuickChip;
    const text =
      chip === "aider"
        ? t("agentQuickChipAiderPrompt")
        : chip === "scan"
          ? t("agentQuickChipScanPrompt")
          : t("agentQuickChipCustomPrompt");
    dAgentQuickAdd.desc = text;
    renderAgentsTab();
    const ta = document.getElementById("d-agent-quick-desc") as HTMLTextAreaElement | null;
    if (ta) {
      ta.focus();
      ta.setSelectionRange(ta.value.length, ta.value.length);
    }
    return;
  }
  if (button.dataset.agentModelToggle) {
    const modelId = button.dataset.agentModelToggle;
    const prevSelected = getEffectiveDraftSelectedModels(dAgentModelDraft);
    const nextSet = new Set(prevSelected);
    if (nextSet.has(modelId)) nextSet.delete(modelId);
    else nextSet.add(modelId);
    const candidates = getDraftCandidateModels(dAgentModelDraft);
    dAgentModelDraft.mode = "selected";
    dAgentModelDraft.selectedModels = candidates.filter((m) => nextSet.has(m));
    if (!nextSet.has(modelId) && dAgentModelDraft.defaultModel === modelId) {
      dAgentModelDraft.defaultModel = "";
    }
    scheduleDashboardEngineModelsSave(dSelectedAgentId);
    renderAgentsTab();
    return;
  }
  if (button.dataset.agentModelDefault) {
    const modelId = button.dataset.agentModelDefault;
    if (dAgentModelDraft.defaultModel === modelId) {
      dAgentModelDraft.defaultModel = "";
    } else {
      dAgentModelDraft.defaultModel = modelId;
      const eff = getEffectiveDraftSelectedModels(dAgentModelDraft);
      if (!eff.includes(modelId)) {
        dAgentModelDraft.mode = "selected";
        dAgentModelDraft.selectedModels = Array.from(new Set([...eff, modelId])).slice(0, 120);
      }
    }
    scheduleDashboardEngineModelsSave(dSelectedAgentId);
    renderAgentsTab();
    return;
  }
  if (button.hasAttribute("data-agent-models-auto-toggle")) {
    if (dAgentModelDraft.mode === "auto") {
      dAgentModelDraft.mode = "selected";
      dAgentModelDraft.selectedModels = getEffectiveDraftSelectedModels(dAgentModelDraft);
    } else {
      dAgentModelDraft.mode = "auto";
      dAgentModelDraft.selectedModels = getDraftCandidateModels(dAgentModelDraft);
    }
    scheduleDashboardEngineModelsSave(dSelectedAgentId);
    renderAgentsTab();
    return;
  }
  if (button.hasAttribute("data-agent-model-search-clear")) {
    dAgentModelDraft.searchQuery = "";
    renderAgentsTab();
    const inp = document.getElementById("d-agent-model-search") as HTMLInputElement | null;
    inp?.focus();
    return;
  }
  if (button.dataset.stageModelClear) {
    const stage = button.dataset.stageModelClear as StageKey;
    const curMap = { ...normalizeStageBindings(draftPrefs.stage_bindings) };
    const existing = curMap[stage];
    if (existing) {
      const nextEntry = { ...existing };
      delete nextEntry.model;
      const isEmpty = !nextEntry.engine_id && !nextEntry.model && !nextEntry.reasoning_effort;
      if (isEmpty) delete curMap[stage];
      else curMap[stage] = nextEntry;
      draftPrefs.stage_bindings = curMap;
      renderOrchestration();
      void saveDashboardPrefs(
        { stage_bindings: { [stage]: isEmpty ? null : nextEntry } },
        { toastOnSuccess: t("stageModelClearedToast") },
      );
    }
    return;
  }
  if (button.hasAttribute("data-agents-import-toggle")) {
    setAgentsPanelMode(dAgentsPanel === "import_export" ? "none" : "import_export");
    renderAgentsTab();
    return;
  }
  if (button.hasAttribute("data-agents-import-pick-file")) {
    const fileEl = document.getElementById("d-agents-import-file") as HTMLInputElement | null;
    fileEl?.click();
    return;
  }
  if (button.dataset.agentsImportConflict) {
    const pol = button.dataset.agentsImportConflict;
    if (pol === "skip" || pol === "overwrite") {
      dAgentsImport.conflictPolicy = pol;
      invalidateAgentsImportPreview(dAgentsImport);
      renderAgentsTab();
    }
    return;
  }
  if (button.hasAttribute("data-agents-import-preview")) {
    void runDashboardAgentsImport(true);
    return;
  }
  if (button.hasAttribute("data-agents-import-apply")) {
    void runDashboardAgentsImport(false);
    return;
  }
  if (button.hasAttribute("data-agents-export")) {
    void exportDashboardAgents();
    return;
  }
  if (button.hasAttribute("data-agents-export-copy") && dAgentsImport.exportJson) {
    await copyWithFeedback(dAgentsImport.exportJson, "agents-export.json");
    showToast(t("agentsExportCopiedToast"));
    return;
  }
  if (button.hasAttribute("data-agents-export-download") && dAgentsImport.exportJson) {
    const blob = new Blob([dAgentsImport.exportJson], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "agy-codex-agents.json";
    a.click();
    URL.revokeObjectURL(url);
    return;
  }
  if (button.dataset.agentDiscoverModels) {
    void discoverDashboardEngineModels(button.dataset.agentDiscoverModels);
    return;
  }
  if (button.dataset.agentSaveModels) {
    void saveDashboardEngineModels(button.dataset.agentSaveModels);
    return;
  }
  if (button.dataset.engineToggleEnabled) {
    void toggleDashboardCustomEngineEnabled(button.dataset.engineToggleEnabled);
    return;
  }
  if (button.hasAttribute("data-stage-bindings-reset")) {
    draftPrefs.stage_bindings = {};
    renderOrchestration();
    void saveDashboardPrefs(
      { stage_bindings: {} },
      { toastOnSuccess: t("stageResetToast") },
    );
    return;
  }
  if (button.hasAttribute("data-agents-quick-add-toggle")) {
    setAgentsPanelMode(dAgentsPanel === "add_ai" ? "none" : "add_ai");
    renderAgentsTab();
    return;
  }
  if (button.hasAttribute("data-agents-quick-copy")) {
    const descEl = document.getElementById("d-agent-quick-desc") as HTMLTextAreaElement | null;
    dAgentQuickAdd.desc = (descEl ? descEl.value : dAgentQuickAdd.desc).trim();
    const prompt = buildAgentQuickAddPrompt(dAgentQuickAdd.name, dAgentQuickAdd.desc);
    await copyWithFeedback(prompt, "/codex-agent");
    showToast(t("agentQuickAddCopiedToast"));
    return;
  }
  if (button.hasAttribute("data-agents-quick-clear")) {
    dAgentQuickAdd.desc = "";
    const ta = document.getElementById("d-agent-quick-desc") as HTMLTextAreaElement | null;
    if (ta) {
      ta.value = "";
      ta.focus();
    }
    const clr = document.getElementById("d-agent-quick-clear") as HTMLButtonElement | null;
    if (clr) clr.hidden = true;
    return;
  }
  if (button.hasAttribute("data-agents-quick-scan")) {
    dAgentQuickAdd.name = "";
    const scanPrompt = t("agentQuickChipScanPrompt");
    dAgentQuickAdd.desc = scanPrompt;
    void launchDashboardAgentSkill(scanPrompt);
    return;
  }
  if (button.hasAttribute("data-agents-quick-launch")) {
    void launchDashboardAgentSkill();
    return;
  }
  if (button.hasAttribute("data-agents-vis-all")) {
    const nextVis = { mode: "all" as const, ids: [] as string[] };
    prefsData.sidebar_engine_visibility = nextVis;
    draftPrefs.sidebar_engine_visibility = nextVis;
    renderAgentsTab();
    void saveDashboardPrefs(
      { sidebar_engine_visibility: nextVis },
      { toastOnSuccess: t("agentsSidebarVisSavedToast") },
    );
    return;
  }
  if (button.hasAttribute("data-agents-vis-ready")) {
    const catalog = resolveEngineCatalog(dEnginesData, normalizeExecutionEngine(prefsData.execution_engine));
    const readyIds = catalog.filter((e) => e.ready && e.enabled).map((e) => e.id);
    const nextVis = { mode: "selected" as const, ids: readyIds };
    prefsData.sidebar_engine_visibility = nextVis;
    draftPrefs.sidebar_engine_visibility = nextVis;
    renderAgentsTab();
    void saveDashboardPrefs(
      { sidebar_engine_visibility: nextVis },
      { toastOnSuccess: t("agentsSidebarVisSavedToast") },
    );
    return;
  }
  if (button.dataset.agentModelsSelect) {
    const modeAction = button.dataset.agentModelsSelect;
    const candidates = getDraftCandidateModels(dAgentModelDraft);
    let nextSelected: string[] = [];
    if (modeAction === "all") {
      nextSelected = [...candidates];
    } else if (modeAction === "discovered") {
      nextSelected = [...dAgentModelDraft.discoveredModels];
    }
    dAgentModelDraft.mode = "selected";
    dAgentModelDraft.selectedModels = nextSelected;
    if (dAgentModelDraft.defaultModel && !nextSelected.includes(dAgentModelDraft.defaultModel)) {
      dAgentModelDraft.defaultModel = "";
    }
    scheduleDashboardEngineModelsSave(dSelectedAgentId);
    renderAgentsTab();
    return;
  }
  if (button.dataset.agentModelAdd) {
    addManualModelsToDraft(button.dataset.agentModelAdd);
    return;
  }
  if (button.hasAttribute("data-engine-open-creator")) {
    setAgentsPanelMode(dAgentsPanel === "add_manual" ? "none" : "add_manual");
    renderActiveAgentsOrOrch();
    return;
  }
  if (button.hasAttribute("data-engine-creator-close")) {
    setAgentsPanelMode("none");
    renderActiveAgentsOrOrch();
    return;
  }
  if (button.hasAttribute("data-engine-creator-adv")) {
    dCustomEngineDraft = readCustomEngineDraftFromDom("d", dCustomEngineDraft);
    dCustomEngineDraft.advancedOpen = !dCustomEngineDraft.advancedOpen;
    renderActiveAgentsOrOrch();
    return;
  }
  if (button.dataset.enginePreset) {
    const preset = button.dataset.enginePreset as "oneshot" | "jsonl" | "aider";
    dCustomEngineDraft = applyCustomEnginePreset(preset, readCustomEngineDraftFromDom("d", dCustomEngineDraft));
    renderActiveAgentsOrOrch();
    return;
  }
  if (button.hasAttribute("data-engine-creator-save")) {
    void saveDashboardCustomEngine();
    return;
  }
  if (button.dataset.engineEdit) {
    const target = dEnginesData.find((e) => e.id === button.dataset.engineEdit);
    if (target) {
      dCustomEngineDraft = customEngineDraftFromSummary(target, dEnginesRevision);
      setAgentsPanelMode("add_manual");
      renderActiveAgentsOrOrch();
    }
    return;
  }
  if (button.dataset.engineDelete) {
    void deleteDashboardCustomEngine(button.dataset.engineDelete);
    return;
  }
  if (button.dataset.engineAction && button.dataset.engineId) {
    const act = button.dataset.engineAction as "probe" | "test_probe" | "test_smoke";
    void runDashboardEngineProbeOrTest(act, button.dataset.engineId);
    return;
  }
  if (button.dataset.globalRulesAction) {
    const act = button.dataset.globalRulesAction as "apply" | "adopt_manual" | "remove" | "refresh";
    if (act === "refresh") {
      void fetchDashboardGlobalRules();
    } else if (act === "apply" || act === "adopt_manual" || act === "remove") {
      void runDashboardGlobalRulesAction(act);
    }
    return;
  }
  if (button.dataset.profOvReset) {
    const pid = button.dataset.profOvReset.trim();
    if (pid) {
      const nextMap = { ...normalizeProfileModelOverrides(draftPrefs.profile_model_overrides) };
      delete nextMap[pid];
      draftPrefs.profile_model_overrides = nextMap;
      const profObj = domainProfiles.find((p) => p.id === pid);
      renderOrchestration();
      void saveDashboardPrefs(
        { profile_model_overrides: { [pid]: null } },
        { toastOnSuccess: t("twoStageResetToast", { name: profileShortLabel(pid, profObj) }) },
      );
    }
    return;
  }
  if (button.dataset.profTpl) {
    const nextTpl = button.dataset.profTpl as ProfileCreatorTemplateStyle;
    const nameEl = document.getElementById("d-prof-name") as HTMLInputElement | null;
    const srcEl = document.getElementById("d-prof-source") as HTMLTextAreaElement | null;
    const baseEl = document.getElementById("d-prof-base") as HTMLSelectElement | null;
    if (nameEl) profileCreatorNameDraft = nameEl.value;
    if (srcEl) profileCreatorSourceDraft = srcEl.value;
    if (baseEl) profileCreatorBaseId = baseEl.value;
    profileCreatorTemplate = nextTpl;
    renderOrchestration();
    return;
  }
  if (button.dataset.profOpenCreator === "dashboard") {
    syncOrchDraftFromDom();
    const nameEl = document.getElementById("d-prof-name") as HTMLInputElement | null;
    const srcEl = document.getElementById("d-prof-source") as HTMLTextAreaElement | null;
    const baseEl = document.getElementById("d-prof-base") as HTMLSelectElement | null;
    if (nameEl) profileCreatorNameDraft = nameEl.value;
    if (srcEl) profileCreatorSourceDraft = srcEl.value;
    if (baseEl) profileCreatorBaseId = baseEl.value;
    profileCreatorOpen = !profileCreatorOpen;
    if (profileCreatorOpen && !profileCreatorBaseId) {
      profileCreatorBaseId = domainProfiles[0]?.id || "software_engineering";
    }
    renderOrchestration();
    return;
  }
  if (button.id === "d-prof-close") {
    profileCreatorOpen = false;
    renderOrchestration();
    return;
  }
  if (button.id === "d-prof-copy") {
    const nameVal = ((document.getElementById("d-prof-name") as HTMLInputElement | null)?.value || "").trim();
    const srcVal = ((document.getElementById("d-prof-source") as HTMLTextAreaElement | null)?.value || "").trim();
    const baseEl = document.getElementById("d-prof-base") as HTMLSelectElement | null;
    if (baseEl) profileCreatorBaseId = baseEl.value;
    const effBase = profileCreatorTemplate === "template_edit" ? (profileCreatorBaseId || "software_engineering") : "";
    profileCreatorNameDraft = nameVal;
    profileCreatorSourceDraft = srcVal;
    const promptText = buildProfileCreatorPrompt(nameVal, srcVal, profileCreatorTemplate, effBase);
    await copyWithFeedback(promptText, "/codex-profile");
    showToast(t("profCopiedToast"));
    return;
  }
  if (button.id === "d-prof-launch") {
    if (profileCreatorLaunching) return;
    const nameVal = ((document.getElementById("d-prof-name") as HTMLInputElement | null)?.value || "").trim();
    const srcVal = ((document.getElementById("d-prof-source") as HTMLTextAreaElement | null)?.value || "").trim();
    const baseEl = document.getElementById("d-prof-base") as HTMLSelectElement | null;
    if (baseEl) profileCreatorBaseId = baseEl.value;
    const effBase = profileCreatorTemplate === "template_edit" ? (profileCreatorBaseId || "software_engineering") : "";
    profileCreatorNameDraft = nameVal;
    profileCreatorSourceDraft = srcVal;
    profileCreatorLaunching = true;
    renderOrchestration();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.APP_LAUNCH_SKILL,
        arguments: {
          name: nameVal || undefined,
          source_text: srcVal || undefined,
          template_mode: profileCreatorTemplate,
          base_profile_id: effBase || undefined,
          skill_command: "/codex-profile",
        },
      });
      const data = extractStructuredPayload<{ launched?: boolean; prompt?: string; conversation_id?: string | null }>(res);
      if (!res?.isError && data?.launched) {
        profileCreatorOpen = false;
        profileCreatorNameDraft = "";
        profileCreatorSourceDraft = "";
        showToast(t("profLaunchedToast"));
      } else {
        const fallbackPrompt = data?.prompt || buildProfileCreatorPrompt(nameVal, srcVal, profileCreatorTemplate, effBase);
        await copyWithFeedback(fallbackPrompt, "/codex-profile");
        showToast(t("profFallbackCopyToast"));
      }
    } catch {
      const fallbackPrompt = buildProfileCreatorPrompt(nameVal, srcVal, profileCreatorTemplate, effBase);
      await copyWithFeedback(fallbackPrompt, "/codex-profile");
      showToast(t("profFallbackCopyToast"));
    } finally {
      profileCreatorLaunching = false;
      renderOrchestration();
    }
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
  if (button.dataset.accAutoSwitch === "d") {
    const accId = button.dataset.accId;
    if (!accId || accountBusy) return;
    const curAcc = (accountPoolData?.accounts || []).find((a) => a.id === accId);
    const nextEnabled = curAcc?.auto_switch_enabled === false;
    accountBusy = true;
    renderDashboardCodexAccounts();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_ACCOUNTS_REMOVE,
        arguments: { account_id: accId, auto_switch_enabled: nextEnabled },
      });
      const err = extractToolError(res);
      if (err) showToast(err, true);
      else {
        const data = extractStructuredPayload<{ pool?: AccountPoolPayload }>(res);
        if (data?.pool) {
          accountPoolReqSeq += 1;
          accountPoolData = data.pool;
        }
        showToast(nextEnabled ? t("autoQueueToastOn") : t("autoQueueToastOff"));
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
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
    void fetchDashboardGlobalRules();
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
    await switchDashboardTab(button.dataset.tab as Tab);
    return;
  }
  if (button.id === "d-discard-all-details" || button.id === "d-reset-model-prefs" || button.id === "d-reset-credit-policy") {
    draftPrefs = structuredClone(prefsData);
    renderOrchestration();
    return;
  }
  if (button.id === "d-save-all-details") {
    if (!prefsLoaded || prefsLoading || prefsLoadFailed) return;
    syncOrchDraftFromDom();
    if (isOrchRightDirty()) {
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
        showToast(t("sbScenarioEmptyErr"), true);
        return;
      }
      await saveDashboardPrefs(
        {
          reset_credit_policy: {
            allow_model_auto_use: Boolean(pol.allow_model_auto_use),
            min_reset_credits_reserve: Math.round(reserve),
            scenarios,
          },
        },
        { accountOnly: true },
      );
    }
    return;
  }
  if (button.dataset.orchEnabled !== undefined) {
    syncOrchDraftFromDom();
    const nextEnabled = button.dataset.orchEnabled !== "false";
    draftPrefs.codex_enabled = nextEnabled;
    renderOrchestration();
    void saveDashboardPrefs(
      { codex_enabled: nextEnabled },
      { toastOnSuccess: nextEnabled ? t("sbCodexSwitchedOnToast") : t("sbCodexSwitchedOffToast") },
    );
    return;
  }
  if (button.dataset.orchIntensity) {
    syncOrchDraftFromDom();
    const nextInt = normalizeCollaborationIntensity(button.dataset.orchIntensity);
    draftPrefs.collaboration_intensity = nextInt;
    renderOrchestration();
    void saveDashboardPrefs({ collaboration_intensity: nextInt }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.dataset.orchEngine) {
    syncOrchDraftFromDom();
    const nextEngine = normalizeExecutionEngine(button.dataset.orchEngine);
    if (nextEngine === "pi" && !piAgentData?.ready) {
      dAccOpen.pi = true;
      renderOrchestration();
      if (!piAgentData && !piAgentLoading) void fetchDashboardPiAgentStatus();
      showToast(t("piToastNotReady"));
      return;
    }
    const targetEng = dEnginesData.find((e) => e.id === nextEngine);
    const prevEngine = normalizeExecutionEngine(draftPrefs.execution_engine);
    draftPrefs.execution_engine = nextEngine;
    if (nextEngine !== "codex" && nextEngine !== "pi" && targetEng && !targetEng.ready) {
      dAccOpen.pi = true;
      renderOrchestration();
      showToast(t("engToastNotReady", { name: engineDisplayLabel(nextEngine, dEnginesData) }));
      return;
    }
    const patch: Record<string, unknown> = { execution_engine: nextEngine };
    if (nextEngine !== prevEngine) {
      const curMap = { ...normalizeStageBindings(draftPrefs.stage_bindings) };
      const clearPatch: Record<string, null> = {};
      for (const stg of ["plan", "execute", "review"] as const) {
        if (curMap[stg] && !curMap[stg]?.engine_id) {
          delete curMap[stg];
          clearPatch[stg] = null;
        }
      }
      if (Object.keys(clearPatch).length > 0) {
        draftPrefs.stage_bindings = curMap;
        patch.stage_bindings = clearPatch;
      }
    }
    renderOrchestration();
    void saveDashboardPrefs(
      patch,
      { toastOnSuccess: t("engToastSwitched", { name: engineDisplayLabel(nextEngine, dEnginesData) }) },
    );
    return;
  }
  if (button.dataset.orchAutonomy) {
    syncOrchDraftFromDom();
    const nextAutonomy = normalizeAutonomyLevel(button.dataset.orchAutonomy);
    draftPrefs.default_autonomy = nextAutonomy;
    renderOrchestration();
    void saveDashboardPrefs({ default_autonomy: nextAutonomy }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.hasAttribute("data-orch-elastic-toggle")) {
    syncOrchDraftFromDom();
    const cur = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    const nextEl = normalizeQuotaElasticity({ enabled: !cur.enabled, mode: cur.mode });
    draftPrefs.quota_elasticity = nextEl;
    renderOrchestration();
    void saveDashboardPrefs({ quota_elasticity: nextEl }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.dataset.orchElastic) {
    syncOrchDraftFromDom();
    const cur = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    const nextEl = normalizeQuotaElasticity({ enabled: cur.enabled, mode: button.dataset.orchElastic });
    draftPrefs.quota_elasticity = nextEl;
    renderOrchestration();
    void saveDashboardPrefs({ quota_elasticity: nextEl }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.dataset.deleteProfile) {
    const pid = button.dataset.deleteProfile;
    const res = await app.callServerTool({
      name: MCP_TOOLS.PROFILES,
      arguments: { action: "delete", profile_id: pid },
    });
    if (res?.isError) {
      showToast(extractToolError(res) || t("sbSaveFailed"), true);
    } else {
      const data = extractStructuredPayload<{ profiles?: DomainProfilePayload[] }>(res);
      if (Array.isArray(data?.profiles)) domainProfiles = data.profiles;
      if (draftPrefs.default_profile === pid) draftPrefs.default_profile = "auto";
      if (inspectedProfileId === pid) inspectedProfileId = "software_engineering";
      renderOrchestration();
      showToast(t("updated"));
    }
    return;
  }
  if (button.dataset.orchExhausted) {
    syncOrchDraftFromDom();
    const nextEx = normalizeExhaustedBehavior(button.dataset.orchExhausted);
    draftPrefs.quota_exhausted_behavior = nextEx;
    renderOrchestration();
    void saveDashboardPrefs({ quota_exhausted_behavior: nextEx }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.dataset.togglePlanExpand) {
    const cid = button.dataset.togglePlanExpand;
    if (expandedPlanCallIds.has(cid)) expandedPlanCallIds.delete(cid);
    else expandedPlanCallIds.add(cid);
    if (snapshot) {
      updateOrbHero(snapshot);
      if (activeTab === "timeline") renderTimeline();
    }
    return;
  }
  if (button.dataset.toggleStepsExpand) {
    const cid = button.dataset.toggleStepsExpand;
    if (expandedStepsCallIds.has(cid)) expandedStepsCallIds.delete(cid);
    else expandedStepsCallIds.add(cid);
    if (snapshot) {
      updateOrbHero(snapshot);
      if (activeTab === "timeline") renderTimeline();
    }
    return;
  }
  if (button.dataset.orbSession !== undefined) {
    overviewSessionFilter = button.dataset.orbSession;
    stickyOverviewPrimaryCallId = null;
    if (snapshot) renderOverview();
    return;
  }
  if (button.dataset.orchSidebarView) {
    syncOrchDraftFromDom();
    const nextView = button.dataset.orchSidebarView === "session" ? "session" : "all";
    draftPrefs.sidebar_default_view = nextView;
    renderOrchestration();
    void saveDashboardPrefs({ sidebar_default_view: nextView }, { toastOnSuccess: t("intelInstantSaved") });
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
        fetchTelemetry(true),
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
    void checkPluginUpdate(false, true);
    return;
  }
  if (button.id === "dash-update-apply") {
    void applyPluginUpdate();
    return;
  }
  if (button.id === "dash-update-details") {
    await switchDashboardTab("system");
    return;
  }
  if (button.id === "dash-update-dismiss") {
    const key = resolveUpdateReminderKey(updateStatus);
    if (key) {
      const prevDismissed = dashDismissedUpdateKey;
      const prevPrefsDismissed = prefsData.dismissed_update_version || "";
      dashDismissedUpdateKey = key;
      prefsData.dismissed_update_version = key;
      draftPrefs.dismissed_update_version = key;
      renderDashboardUpdateBanner();
      const saved = await saveDashboardPrefs(
        { dismissed_update_version: key },
        { dismissUpdateOnly: true, toastOnSuccess: t("updBannerDismissedToast") },
      );
      if (!saved) {
        dashDismissedUpdateKey = prevDismissed;
        prefsData.dismissed_update_version = prevPrefsDismissed;
        draftPrefs.dismissed_update_version = prevPrefsDismissed;
        renderDashboardUpdateBanner();
      }
    } else {
      renderDashboardUpdateBanner();
    }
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
      telemetryReqSeq += 1;
      telemetryInFlight = null;
      lastTelemetryRevision = null;
      await fetchTelemetry(true);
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
      await fetchTelemetry(true);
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

const dashClockTimer = window.setInterval(() => {
  if (document.hidden || !activeClocks.size) return;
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
  const delayMs = hasActive ? 1000 : dashWindowFocused ? 10000 : 20000;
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
  window.clearInterval(dashClockTimer);
  window.clearInterval(dashQuotaPollTimer);
  window.clearInterval(dashTiboPollTimer);
  if (dashTelemetryPollTimer !== null) {
    window.clearTimeout(dashTelemetryPollTimer);
    dashTelemetryPollTimer = null;
  }
  return {};
};

scheduleDashTelemetryPoll();

window.addEventListener("blur", () => {
  dashWindowFocused = false;
  scheduleDashTelemetryPoll();
});

window.addEventListener("focus", () => {
  dashWindowFocused = true;
  if (!dashTornDown && !document.hidden && autoRefresh) {
    void fetchTelemetry().finally(() => scheduleDashTelemetryPoll());
  }
});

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
    telemetryReqSeq += 1;
    telemetryInFlight = null;
    const data = normalizeTelemetrySnapshot(rawData);
    lastTelemetryRevision = typeof data.revision === "string" && data.revision ? data.revision : null;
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
void fetchDomainProfiles();
void fetchDashboardGlobalRules();
void fetchDashboardPiAgentStatus();
void fetchDashboardAccountPool();
void agyCtrl.fetchOverview(true);

async function checkPluginUpdate(silent = false, force = !silent): Promise<void> {
  if (checkingUpdate || applyingUpdate) return;
  checkingUpdate = true;
  confirmUpdateOpen = false;
  renderSystem();
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_CHECK_UPDATE, arguments: { fetch: true, force } });
    const data = extractStructuredPayload<UpdateStatusPayload>(res);
    if (data) {
      updateStatus = data;
      if (!silent) {
        if (!data.ok && data.error) showToast(t("updFailed", { err: data.error.slice(0, 60) }));
        else if (data.has_update && data.update_mode === "release" && data.latest_version) {
          showToast(t("updReleaseAvailable", { ver: data.latest_version }));
        } else if (data.has_update) showToast(t("updAvailable", { n: data.behind_count || 0 }));
        else showToast(t("updUpToDate"));
      }
      renderDashboardUpdateBanner();
    }
  } catch (err) {
    if (!silent) showToast(t("updFailed", { err: String(err).slice(0, 60) }));
  } finally {
    checkingUpdate = false;
    renderSystem();
    renderDashboardUpdateBanner();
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
    renderDashboardUpdateBanner();
  }
}

function buildProfileCreatorPrompt(
  name: string,
  source: string,
  templateStyle: ProfileCreatorTemplateStyle = "template_edit",
  baseProfileId = "",
): string {
  const tplLabels: Record<ProfileCreatorTemplateStyle, string> = {
    template_edit: "方式 1 · 基于标准两阶段领域画像模板微调（Neon 初稿定稿 + Astra 审核/实施/验收）",
    distill_custom: "方式 2 · 从参考方法论 / 场景描述自动提炼并对齐两阶段领域画像契约",
  };
  const parts = ["/codex-profile", "请帮我创建一个新的自定义领域协同画像：", `生成方式：${tplLabels[templateStyle]}`];
  if (templateStyle === "template_edit" && baseProfileId) {
    const refProf = domainProfiles.find((p) => p.id === baseProfileId);
    const label = refProf ? `${refProf.name_zh || refProf.name} (${refProf.id})` : baseProfileId;
    parts.push(`参考基准画像：${label}`);
  }
  if (name) parts.push(`期望画像名称：${name}`);
  if (source) parts.push(`\n参考场景 / 方法论 / 定制要求：\n${source}`);
  return parts.join("\n");
}

async function fetchDomainProfiles(): Promise<void> {
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.PROFILES,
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

async function fetchPrefs(forceResetDraft = false): Promise<void> {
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
      const hadUnsaved =
        !forceResetDraft && prefsLoaded && activeTab === "orchestration" && (isOrchLeftDirty() || isOrchRightDirty());
      prefsLoaded = true;
      prefsLoadFailed = false;
      prefsData = normalizePrefs(data);
      if (!hadUnsaved) draftPrefs = structuredClone(prefsData);
      if (prefsData.auto_check_update !== false && !autoUpdateCheckedOnce) {
        autoUpdateCheckedOnce = true;
        void checkPluginUpdate(true, false);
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
      renderDashboardUpdateBanner();
      renderDashboardAgyAlert();
      renderSystem();
    }
  }
}

let dashboardSaveQueue: Promise<void> = Promise.resolve();

function saveDashboardPrefs(
  payload: Record<string, unknown>,
  options: {
    accountOnly?: boolean;
    dismissUpdateOnly?: boolean;
    strategyOnly?: boolean;
    exhaustedOnly?: boolean;
    toastOnSuccess?: string;
  } = {},
): Promise<boolean> {
  const run = async (): Promise<boolean> => {
    const isAccountScoped = Boolean(options.accountOnly || options.dismissUpdateOnly);
    const seq = ++prefsReqSeq;
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.APP_SET_PREFS, arguments: payload });
      if (!isAccountScoped && seq !== prefsReqSeq) return false;
      const data = extractStructuredPayload<UserPrefsPayload>(res);
      if (data && !res?.isError) {
        const normalized = normalizePrefs(data);
        prefsLoaded = true;
        prefsLoading = false;
        if (options.dismissUpdateOnly) {
          prefsData.dismissed_update_version = normalized.dismissed_update_version;
          draftPrefs.dismissed_update_version = normalized.dismissed_update_version;
          renderDashboardUpdateBanner();
        } else if (options.accountOnly) {
          prefsData.reset_credit_policy = structuredClone(normalized.reset_credit_policy);
          prefsData.auto_check_update = normalized.auto_check_update;
          prefsData.dismissed_update_version = normalized.dismissed_update_version;
          prefsData.quota_guard_5h_min_remaining_percent = normalized.quota_guard_5h_min_remaining_percent;
          prefsData.tibo_monitor_enabled = normalized.tibo_monitor_enabled;
          prefsData.account_rotation_enabled = normalized.account_rotation_enabled;
          prefsData.account_proactive_earliest_reset = normalized.account_proactive_earliest_reset;
          draftPrefs.reset_credit_policy = structuredClone(normalized.reset_credit_policy);
          draftPrefs.auto_check_update = normalized.auto_check_update;
          draftPrefs.dismissed_update_version = normalized.dismissed_update_version;
          renderDashboardUpdateBanner();
          draftPrefs.quota_guard_5h_min_remaining_percent = normalized.quota_guard_5h_min_remaining_percent;
          draftPrefs.tibo_monitor_enabled = normalized.tibo_monitor_enabled;
          draftPrefs.account_rotation_enabled = normalized.account_rotation_enabled;
          draftPrefs.account_proactive_earliest_reset = normalized.account_proactive_earliest_reset;
          void fetchQuota(false);
          void fetchDashboardTiboStatus(false);
          void fetchDashboardAccountPool();
        } else if (options.strategyOnly) {
          prefsLoadFailed = false;
          prefsData.collaboration_intensity = normalized.collaboration_intensity;
          draftPrefs.collaboration_intensity = normalized.collaboration_intensity;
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
        if (!options.dismissUpdateOnly) {
          await fetchPrefs(true);
        }
        return false;
      }
    } catch (err) {
      if (!isAccountScoped && seq !== prefsReqSeq) return false;
      const msg = err instanceof Error ? err.message : String(err || "");
      showToast(msg ? `${t("sbSaveFailed")}: ${msg.slice(0, 80)}` : t("sbSaveFailed"));
      if (!options.dismissUpdateOnly) {
        await fetchPrefs(true);
      }
      return false;
    }
  };
  const next = dashboardSaveQueue.then(run, run);
  dashboardSaveQueue = next.then(() => undefined, () => undefined);
  return next;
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
        const prevPoolSig = (accountPoolData?.accounts || [])
          .map((a) => `${a.id}:${a.codex_home || ""}:${a.enabled ? 1 : 0}`)
          .join("|");
        const nextPoolSig = (data.accounts || [])
          .map((a) => `${a.id}:${a.codex_home || ""}:${a.enabled ? 1 : 0}`)
          .join("|");
        accountPoolData = data;
        accountPoolError = null;
        if (activeChanged || (prevPoolSig && prevPoolSig !== nextPoolSig)) {
          void fetchDashboardGlobalRules();
          void fetchDashboardPiAgentStatus();
        }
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

async function fetchDashboardGlobalRules(): Promise<void> {
  if (globalRulesBusy) return;
  const reqSeq = ++globalRulesReqSeq;
  globalRulesLoading = true;
  if (activeTab === "orchestration") renderOrchestration();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_GLOBAL_RULES,
      arguments: { action: "status", scope: "all" },
    });
    if (reqSeq !== globalRulesReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      globalRulesError = toolErr;
    } else {
      const data = extractStructuredPayload<GlobalRulesPayload>(res);
      if (data) {
        globalRulesData = data;
        globalRulesError = null;
      }
    }
  } catch (err) {
    if (reqSeq !== globalRulesReqSeq) return;
    globalRulesError = extractToolError(null, err) || "Unavailable";
  } finally {
    if (reqSeq === globalRulesReqSeq) {
      globalRulesLoading = false;
      if (activeTab === "orchestration") renderOrchestration();
    }
  }
}

async function runDashboardGlobalRulesAction(action: "apply" | "adopt_manual" | "remove"): Promise<void> {
  if (globalRulesBusy) return;
  const reqSeq = ++globalRulesReqSeq;
  globalRulesBusy = true;
  globalRulesError = null;
  if (activeTab === "orchestration") renderOrchestration();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_GLOBAL_RULES,
      arguments: { action, scope: "all" },
    });
    if (reqSeq !== globalRulesReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      globalRulesError = toolErr;
      showToast(t("antiDefToastFailed", { msg: toolErr }), true);
    } else {
      const data = extractStructuredPayload<GlobalRulesPayload>(res);
      if (data) {
        globalRulesData = data;
        globalRulesError = null;
        const toast = formatGlobalRulesActionToast(action, data);
        showToast(toast.text, toast.isError);
      }
    }
  } catch (err) {
    if (reqSeq !== globalRulesReqSeq) return;
    const msg = extractToolError(null, err) || "Unavailable";
    globalRulesError = msg;
    showToast(t("antiDefToastFailed", { msg }), true);
  } finally {
    if (reqSeq === globalRulesReqSeq) {
      globalRulesBusy = false;
      if (activeTab === "orchestration") renderOrchestration();
    }
  }
}

async function fetchDashboardPiAgentStatus(): Promise<void> {
  if (piAgentBusy) return;
  const reqSeq = ++piAgentReqSeq;
  piAgentLoading = true;
  if (activeTab === "orchestration") renderOrchestration();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_PI_AGENT,
      arguments: { action: "status" },
    });
    if (reqSeq !== piAgentReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      piAgentError = toolErr;
    } else {
      const data = extractStructuredPayload<PiAgentStatusPayload>(res);
      if (data) {
        piAgentData = data;
        if (Array.isArray(data.engines)) dEnginesData = data.engines;
        if (typeof data.engines_revision === "number") dEnginesRevision = data.engines_revision;
        const selObj = dEnginesData.find((e) => e.id === dSelectedAgentId);
        if (selObj && (!dAgentModelDraft.dirty || dAgentModelDraft.engineId !== selObj.id)) {
          dAgentModelDraft = modelDraftFromEngine(selObj, dEnginesRevision);
        }
        piAgentError = null;
      }
    }
  } catch (err) {
    if (reqSeq !== piAgentReqSeq) return;
    piAgentError = extractToolError(null, err) || "Unavailable";
  } finally {
    if (reqSeq === piAgentReqSeq) {
      piAgentLoading = false;
      renderActiveAgentsOrOrch();
    }
  }
}

async function runDashboardCodexRuntimeAction(
  action: "setup_codex" | "remove_managed_codex",
): Promise<void> {
  if (codexInstallBusy) return;
  const reqSeq = ++codexInstallReqSeq;
  codexInstallBusy = true;
  codexInstallError = null;
  renderActiveAgentsOrOrch();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_PI_AGENT,
      arguments: { action },
    });
    if (reqSeq !== codexInstallReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      codexInstallError = toolErr;
      showToast(t("codexRtToastFailed", { msg: toolErr }), true);
    } else {
      const payload = extractStructuredPayload<PiAgentActionPayload>(res);
      if (payload?.status) {
        piAgentData = payload.status;
        if (Array.isArray(payload.status.engines)) dEnginesData = payload.status.engines;
        if (typeof payload.status.engines_revision === "number") dEnginesRevision = payload.status.engines_revision;
      }
      if (payload?.codex_runtime && piAgentData) {
        piAgentData = { ...piAgentData, codex_runtime: payload.codex_runtime };
      }
      if (Array.isArray(payload?.engines)) dEnginesData = payload.engines;
      if (typeof payload?.engines_revision === "number") dEnginesRevision = payload.engines_revision;
      if (!payload?.ok) {
        const msg = payload?.error || payload?.message || "Invalid response";
        codexInstallError = msg;
        showToast(t("codexRtToastFailed", { msg }), true);
      } else {
        codexInstallError = null;
        if (action === "remove_managed_codex") {
          showToast(t("codexRtToastRemoved"));
        } else {
          const authReady = Boolean(payload?.codex_runtime?.auth_ready ?? payload?.status?.codex_runtime?.auth_ready);
          showToast(authReady ? t("codexRtToastInstalled") : t("codexRtToastInstalledNeedAuth"));
        }
      }
    }
  } catch (err) {
    if (reqSeq !== codexInstallReqSeq) return;
    const msg = extractToolError(null, err) || "Unavailable";
    codexInstallError = msg;
    showToast(t("codexRtToastFailed", { msg }), true);
  } finally {
    if (reqSeq === codexInstallReqSeq) {
      codexInstallBusy = false;
      renderActiveAgentsOrOrch();
    }
  }
}

async function runDashboardPiAgentAction(
  kind: "setup_and_use" | "reinstall" | "sync_auth" | "remove_managed",
): Promise<void> {
  if (piAgentBusy) return;
  const reqSeq = ++piAgentReqSeq;
  piAgentBusy = true;
  piAgentError = null;
  dAccOpen.pi = true;
  renderActiveAgentsOrOrch();
  const toolArgs =
    kind === "setup_and_use"
      ? { action: "setup", switch_to_pi: true }
      : kind === "reinstall"
        ? { action: "setup", force_reinstall: true }
        : { action: kind };
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_PI_AGENT,
      arguments: toolArgs,
    });
    if (reqSeq !== piAgentReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      piAgentError = toolErr;
      showToast(t("piToastFailed", { msg: toolErr }), true);
    } else {
      const payload = extractStructuredPayload<PiAgentActionPayload>(res);
      if (payload?.status) {
        piAgentData = payload.status;
        if (Array.isArray(payload.status.engines)) dEnginesData = payload.status.engines;
        if (typeof payload.status.engines_revision === "number") dEnginesRevision = payload.status.engines_revision;
      }
      if (Array.isArray(payload?.engines)) dEnginesData = payload.engines;
      if (typeof payload?.revision === "number") dEnginesRevision = payload.revision;
      if (payload && !payload.ok) {
        const msg = payload.error || payload.message || "error";
        piAgentError = msg;
        showToast(t("piToastFailed", { msg }), true);
      } else if (payload) {
        piAgentError = null;
        if (payload.switched_to_pi) {
          prefsData.execution_engine = "pi";
          draftPrefs.execution_engine = "pi";
          showToast(t("piToastSetupAndSwitched"));
        } else if (kind === "remove_managed") {
          if (payload.status?.execution_engine === "codex") {
            prefsData.execution_engine = "codex";
            draftPrefs.execution_engine = "codex";
          }
          showToast(t("piToastRemoved"));
        } else if (kind === "sync_auth") {
          showToast(t("piToastSyncOk"));
        } else {
          showToast(t("piToastSetupOk"));
        }
      }
    }
  } catch (err) {
    if (reqSeq !== piAgentReqSeq) return;
    const msg = extractToolError(null, err) || "Unavailable";
    piAgentError = msg;
    showToast(t("piToastFailed", { msg }), true);
  } finally {
    if (reqSeq === piAgentReqSeq) {
      piAgentBusy = false;
      renderActiveAgentsOrOrch();
    }
  }
}

async function runDashboardEngineProbeOrTest(
  kind: "probe" | "test_probe" | "test_smoke",
  engineId: string,
): Promise<void> {
  if (dEngineTesting) return;
  dEngineTesting = true;
  piAgentError = null;
  renderActiveAgentsOrOrch();
  try {
    const testModelSel = document.getElementById("d-agent-test-model") as HTMLSelectElement | null;
    const chosenTestModel = (testModelSel ? testModelSel.value : dAgentTestModel).trim();
    const args: Record<string, unknown> =
      kind === "probe"
        ? { action: "engine_probe", engine_id: engineId, force_probe: true }
        : {
            action: "engine_test",
            engine_id: engineId,
            run_smoke_prompt: kind === "test_smoke",
            ...(kind === "test_smoke" && chosenTestModel ? { test_model: chosenTestModel } : {}),
          };
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_PI_AGENT, arguments: args });
    const toolErr = extractToolError(res);
    if (toolErr) {
      piAgentError = toolErr;
      showToast(t("engToastFailed", { msg: toolErr }), true);
      return;
    }
    const payload = extractStructuredPayload<PiAgentActionPayload>(res);
    if (Array.isArray(payload?.engines)) {
      dEnginesData = payload.engines;
      if (typeof payload?.revision === "number") dEnginesRevision = payload.revision;
    }
    if (payload?.engine) {
      const idx = dEnginesData.findIndex((e) => e.id === payload.engine!.id);
      if (idx >= 0) dEnginesData[idx] = payload.engine;
      else dEnginesData = [...dEnginesData, payload.engine];
    }
    if (kind !== "probe" && payload) {
      dEngineTestResult = {
        ok: Boolean(payload.ok),
        action: payload.action,
        engine_id: payload.engine_id || engineId,
        mode: payload.mode,
        duration_ms: payload.duration_ms,
        version: payload.version,
        executable: payload.executable,
        output_preview: payload.output_preview,
        tested_model: payload.tested_model ?? (chosenTestModel || null),
        confirmed_model: payload.confirmed_model ?? null,
        error: payload.error || (!payload.ok ? payload.message : null),
        engine: payload.engine,
      };
      showToast(
        payload.ok
          ? kind === "test_smoke"
            ? t("engTestOkSmoke", { ms: payload.duration_ms ?? 0 })
            : t("engTestOkProbe", { ms: payload.duration_ms ?? 0 })
          : t("engTestFailed", { msg: payload.error || payload.message || "error" }),
        !payload.ok,
      );
    } else {
      showToast(t("updated"));
    }
  } catch (err) {
    const msg = extractToolError(null, err) || "Unavailable";
    piAgentError = msg;
    showToast(t("engToastFailed", { msg }), true);
  } finally {
    dEngineTesting = false;
    renderActiveAgentsOrOrch();
  }
}

function buildAgentQuickAddPrompt(name: string, desc: string): string {
  const parts = ["/codex-agent"];
  if (name || desc) {
    parts.push("请帮我接入或配置执行智能体，并自动识别已接入的模型：");
    if (name) parts.push(`目标智能体：${name}`);
    if (desc) parts.push(`\n补充描述与需求：\n${desc}`);
  }
  return parts.join("\n");
}

async function launchDashboardAgentSkill(overrideDesc?: string): Promise<void> {
  if (dAgentQuickAdd.launching) return;
  const descEl = document.getElementById("d-agent-quick-desc") as HTMLTextAreaElement | null;
  const nameVal = dAgentQuickAdd.name.trim();
  const descVal = (overrideDesc !== undefined ? overrideDesc : descEl ? descEl.value : dAgentQuickAdd.desc).trim();
  dAgentQuickAdd.desc = descVal;
  dAgentQuickAdd.launching = true;
  renderAgentsTab();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_LAUNCH_SKILL,
      arguments: {
        name: nameVal || undefined,
        source_text: descVal || undefined,
        skill_command: "/codex-agent",
      },
    });
    const data = extractStructuredPayload<{ launched?: boolean; prompt?: string }>(res);
    if (!res?.isError && data?.launched) {
      dAgentQuickAdd = createEmptyAgentsQuickAddState();
      setAgentsPanelMode("none");
      showToast(t("agentQuickAddLaunchedToast"));
    } else {
      const fallbackPrompt = data?.prompt || buildAgentQuickAddPrompt(nameVal, descVal);
      await copyWithFeedback(fallbackPrompt, "/codex-agent");
      showToast(t("agentQuickAddFallbackCopyToast"));
    }
  } catch {
    const fallbackPrompt = buildAgentQuickAddPrompt(nameVal, descVal);
    await copyWithFeedback(fallbackPrompt, "/codex-agent");
    showToast(t("agentQuickAddFallbackCopyToast"));
  } finally {
    dAgentQuickAdd.launching = false;
    renderAgentsTab();
  }
}

async function discoverDashboardEngineModels(engineId: string): Promise<void> {
  if (dAgentModelDraft.discovering) return;
  flushPendingDashboardModelSave();
  if (dSelectedAgentId === engineId) {
    dAgentModelDraft.engineId = engineId;
    dAgentModelDraft.discovering = true;
  }
  renderAgentsTab();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_PI_AGENT,
      arguments: { action: "engine_models", engine_id: engineId, refresh: true },
    });
    const toolErr = extractToolError(res);
    if (toolErr) {
      showToast(t("engToastFailed", { msg: toolErr }), true);
      return;
    }
    const payload = extractStructuredPayload<PiAgentActionPayload>(res);
    if (payload?.engine) {
      const idx = dEnginesData.findIndex((e) => e.id === payload.engine!.id);
      if (idx >= 0) dEnginesData[idx] = payload.engine;
      else dEnginesData = [...dEnginesData, payload.engine];
    }
    const discovered = Array.isArray(payload?.discovered_models)
      ? payload.discovered_models
      : Array.isArray(payload?.engine?.discovered_models)
        ? payload.engine.discovered_models
        : [];
    const presets = Array.isArray(payload?.preset_models)
      ? payload.preset_models
      : Array.isArray(payload?.engine?.preset_models)
        ? payload.engine.preset_models
        : dAgentModelDraft.presetModels;
    const name = engineDisplayLabel(engineId, dEnginesData);
    if (dSelectedAgentId === engineId && dAgentModelDraft.engineId === engineId) {
      dAgentModelDraft.discoveredModels = Array.from(new Set(discovered)).slice(0, 120);
      dAgentModelDraft.presetModels = Array.from(new Set(presets)).slice(0, 120);
      if (dAgentModelDraft.mode === "auto") {
        dAgentModelDraft.selectedModels = getDraftCandidateModels(dAgentModelDraft);
      }
    }
    if (discovered.length) {
      showToast(t("agentsModelsDiscoveredToast", { name, n: discovered.length }));
    } else {
      showToast(t("agentsModelsDiscoveryEmpty", { name }));
    }
  } catch (err) {
    showToast(t("engToastFailed", { msg: extractToolError(null, err) || "Unavailable" }), true);
  } finally {
    if (dAgentModelDraft.engineId === engineId) {
      dAgentModelDraft.discovering = false;
    }
    renderAgentsTab();
  }
}

async function saveDashboardEngineModels(
  engineId: string,
  explicitSnap?: AgentsModelCatalogDraft,
): Promise<void> {
  const isCurrent = !explicitSnap && dAgentModelDraft.engineId === engineId;
  if (isCurrent && dAgentModelDraft.saving) {
    // Another save is in flight; keep dirty=true so it flushes right after completion.
    dAgentModelDraft.dirty = true;
    return;
  }
  let srcDraft: AgentsModelCatalogDraft;
  if (explicitSnap) {
    srcDraft = explicitSnap;
  } else if (dAgentModelDraft.engineId === engineId) {
    srcDraft = dAgentModelDraft;
  } else {
    const targetEng = dEnginesData.find((e) => e.id === engineId);
    if (!targetEng) return;
    srcDraft = modelDraftFromEngine(targetEng, dEnginesRevision);
  }
  const defaultModel = srcDraft.defaultModel.trim();
  const mode = srcDraft.mode;
  const configuredModels = [...srcDraft.configuredModels];
  const selectedModels = getEffectiveDraftSelectedModels(srcDraft);
  if (mode === "selected" && defaultModel && !selectedModels.includes(defaultModel)) {
    if (dSelectedAgentId === engineId && dAgentModelDraft.engineId === engineId) {
      dAgentModelDraft.saveError = t("agentsModelDefaultNotSelectedErr");
      renderAgentsTab();
    }
    showToast(t("agentsModelDefaultNotSelectedErr"), true);
    return;
  }
  const expectedRev = srcDraft.baseRevision ?? dEnginesRevision;
  if (!explicitSnap && dAgentModelDraft.engineId === engineId) {
    dAgentModelDraft = {
      ...dAgentModelDraft,
      engineId,
      defaultModel,
      configuredModels,
      selectedModels,
      dirty: false,
      saving: true,
      savedPulse: false,
      saveError: null,
      discovering: false,
    };
    renderAgentsTab();
  }
  try {
    const args: Record<string, unknown> = {
      action: "engine_models",
      engine_id: engineId,
      default_model: defaultModel,
      models: configuredModels,
      model_selection_mode: mode,
      ...(mode === "selected" ? { selected_models: selectedModels } : {}),
    };
    if (expectedRev !== null) args.expected_revision = expectedRev;
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_PI_AGENT, arguments: args });
    const toolErr = extractToolError(res);
    if (toolErr) {
      if (dSelectedAgentId === engineId && dAgentModelDraft.engineId === engineId) {
        dAgentModelDraft.dirty = true;
        dAgentModelDraft.saveError = toolErr;
      }
      showToast(t("engToastFailed", { msg: toolErr }), true);
      return;
    }
    const payload = extractStructuredPayload<PiAgentActionPayload>(res);
    if (Array.isArray(payload?.engines)) dEnginesData = payload.engines;
    else if (payload?.engine) {
      const idx = dEnginesData.findIndex((e) => e.id === payload.engine!.id);
      if (idx >= 0) dEnginesData[idx] = payload.engine;
    }
    if (typeof payload?.revision === "number") dEnginesRevision = payload.revision;
    else if (typeof payload?.engines_revision === "number") dEnginesRevision = payload.engines_revision;
    const updated = dEnginesData.find((e) => e.id === engineId);
    if (updated && dSelectedAgentId === engineId && dAgentModelDraft.engineId === engineId) {
      if (dAgentModelDraft.dirty) {
        // User made more edits while request was in flight; refresh revision and queue follow-up save.
        dAgentModelDraft.baseRevision = dEnginesRevision;
        scheduleDashboardEngineModelsSave(engineId);
      } else {
        const keepSearch = dAgentModelDraft.searchQuery;
        const keepManual = dAgentModelDraft.manualInput;
        dAgentModelDraft = {
          ...modelDraftFromEngine(updated, dEnginesRevision),
          searchQuery: keepSearch,
          manualInput: keepManual,
          savedPulse: true,
        };
        if (dAgentSavedPulseTimer !== null) window.clearTimeout(dAgentSavedPulseTimer);
        dAgentSavedPulseTimer = window.setTimeout(() => {
          dAgentSavedPulseTimer = null;
          if (dAgentModelDraft.engineId === engineId && dAgentModelDraft.savedPulse) {
            dAgentModelDraft.savedPulse = false;
            if (activeTab === "agents") renderAgentsTab();
          }
        }, 2200);
      }
    }
  } catch (err) {
    const errMsg = extractToolError(null, err) || "Unavailable";
    if (dSelectedAgentId === engineId && dAgentModelDraft.engineId === engineId) {
      dAgentModelDraft.dirty = true;
      dAgentModelDraft.saveError = errMsg;
    }
    showToast(t("engToastFailed", { msg: errMsg }), true);
  } finally {
    if (dAgentModelDraft.engineId === engineId) {
      dAgentModelDraft.saving = false;
    }
    renderActiveAgentsOrOrch();
  }
}

async function toggleDashboardCustomEngineEnabled(engineId: string): Promise<void> {
  const target = dEnginesData.find((e) => e.id === engineId);
  if (!target || target.builtin || !target.custom_config) return;
  piAgentBusy = true;
  renderAgentsTab();
  try {
    const nextCfg = { ...target.custom_config, id: target.id, enabled: !target.enabled };
    const args: Record<string, unknown> = { action: "engine_save", engine: nextCfg, create_only: false };
    if (dEnginesRevision !== null) args.expected_revision = dEnginesRevision;
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_PI_AGENT, arguments: args });
    const toolErr = extractToolError(res);
    if (toolErr) {
      showToast(t("engToastFailed", { msg: toolErr }), true);
      return;
    }
    const data = extractStructuredPayload<PiAgentActionPayload>(res);
    if (Array.isArray(data?.engines)) dEnginesData = data.engines;
    if (typeof data?.revision === "number") dEnginesRevision = data.revision;
    showToast(t("updated"));
  } catch (err) {
    showToast(t("engToastFailed", { msg: extractToolError(null, err) || "Unavailable" }), true);
  } finally {
    piAgentBusy = false;
    renderActiveAgentsOrOrch();
  }
}

async function exportDashboardAgents(): Promise<void> {
  setAgentsPanelMode("import_export");
  dAgentsImport.busy = true;
  dAgentsImport.error = null;
  renderAgentsTab();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_PI_AGENT,
      arguments: { action: "engine_export" },
    });
    const toolErr = extractToolError(res);
    if (toolErr) {
      dAgentsImport.error = toolErr;
      return;
    }
    const data = extractStructuredPayload<PiAgentActionPayload>(res);
    if (data?.bundle) {
      dAgentsImport.exportJson = JSON.stringify(data.bundle, null, 2);
      showToast(t("agentsExportCopiedToast"));
      await copyWithFeedback(dAgentsImport.exportJson, "agy-codex-agents.json");
    }
  } catch (err) {
    dAgentsImport.error = extractToolError(null, err) || "Unavailable";
  } finally {
    dAgentsImport.busy = false;
    renderAgentsTab();
  }
}

async function runDashboardAgentsImport(dryRun: boolean): Promise<void> {
  const ta = document.getElementById("d-agents-import-json") as HTMLTextAreaElement | null;
  const raw = (ta ? ta.value : dAgentsImport.jsonText).trim();
  dAgentsImport.jsonText = raw;
  if (!raw) {
    dAgentsImport.error = t("agentsImportEmptyErr");
    renderAgentsTab();
    return;
  }
  let bundle: Record<string, unknown>;
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("JSON must be an object");
    }
    bundle = parsed as Record<string, unknown>;
  } catch (err) {
    dAgentsImport.error = err instanceof Error ? err.message : t("agentsImportEmptyErr");
    renderAgentsTab();
    return;
  }
  dAgentsImport.busy = true;
  dAgentsImport.error = null;
  const reqSeq = dryRun ? ++dAgentsImport.previewSeq : dAgentsImport.previewSeq;
  const reqPolicy = dAgentsImport.conflictPolicy;
  const reqJson = raw;
  renderAgentsTab();
  try {
    if (
      !dryRun &&
      (dAgentsImport.previewRevision === null ||
        dAgentsImport.previewPolicy !== reqPolicy ||
        dAgentsImport.previewJson !== reqJson)
    ) {
      dAgentsImport.error = "Preview required before applying import.";
      invalidateAgentsImportPreview(dAgentsImport);
      return;
    }
    const args: Record<string, unknown> = {
      action: "engine_import",
      bundle,
      conflict_policy: reqPolicy,
      dry_run: dryRun,
    };
    if (!dryRun && dAgentsImport.previewRevision !== null) {
      args.expected_revision = dAgentsImport.previewRevision;
    }
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_PI_AGENT, arguments: args });
    if (dryRun && (reqSeq !== dAgentsImport.previewSeq || dAgentsImport.conflictPolicy !== reqPolicy || dAgentsImport.jsonText.trim() !== reqJson)) {
      return;
    }
    const toolErr = extractToolError(res);
    if (toolErr) {
      dAgentsImport.error = toolErr;
      if (!dryRun && /ENGINE_REVISION_CONFLICT/i.test(toolErr)) {
        invalidateAgentsImportPreview(dAgentsImport);
      }
      return;
    }
    const data = extractStructuredPayload<PiAgentActionPayload>(res);
    if (dryRun) {
      dAgentsImport.preview = data?.preview || null;
      dAgentsImport.previewRevision =
        typeof data?.engines_revision === "number"
          ? data.engines_revision
          : typeof data?.revision === "number"
            ? data.revision
            : null;
      dAgentsImport.previewPolicy = reqPolicy;
      dAgentsImport.previewJson = reqJson;
    } else {
      if (Array.isArray(data?.engines)) dEnginesData = data.engines;
      if (typeof data?.revision === "number") dEnginesRevision = data.revision;
      else if (typeof data?.engines_revision === "number") dEnginesRevision = data.engines_revision;
      invalidateAgentsImportPreview(dAgentsImport);
      dAgentsImport.jsonText = "";
      showToast(
        t("agentsImportDoneToast", {
          create: data?.created?.length ?? 0,
          overwrite: data?.overwritten?.length ?? 0,
          skip: data?.skipped?.length ?? 0,
        }),
      );
    }
  } catch (err) {
    dAgentsImport.error = extractToolError(null, err) || "Unavailable";
  } finally {
    dAgentsImport.busy = false;
    renderActiveAgentsOrOrch();
  }
}

async function saveDashboardCustomEngine(): Promise<void> {
  if (dCustomEngineDraft.saving) return;
  dCustomEngineDraft = readCustomEngineDraftFromDom("d", dCustomEngineDraft);
  const { payload, error } = draftToCustomEnginePayload(dCustomEngineDraft);
  if (error || !payload) {
    dCustomEngineDraft.error = error || t("sbSaveFailed");
    renderActiveAgentsOrOrch();
    return;
  }
  dCustomEngineDraft.saving = true;
  dCustomEngineDraft.error = null;
  renderActiveAgentsOrOrch();
  try {
    const args: Record<string, unknown> = {
      action: "engine_save",
      engine: payload,
      create_only: !dCustomEngineDraft.editingId,
    };
    if (dCustomEngineDraft.baseRevision !== null) {
      args.expected_revision = dCustomEngineDraft.baseRevision;
    }
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_PI_AGENT, arguments: args });
    const toolErr = extractToolError(res);
    if (toolErr) {
      dCustomEngineDraft.error = toolErr;
      showToast(t("engToastFailed", { msg: toolErr }), true);
      return;
    }
    const data = extractStructuredPayload<PiAgentActionPayload>(res);
    if (data && !data.ok) {
      dCustomEngineDraft.error = data.error || data.message || "error";
      showToast(t("engToastFailed", { msg: dCustomEngineDraft.error }), true);
      return;
    }
    if (Array.isArray(data?.engines)) dEnginesData = data.engines;
    if (typeof data?.revision === "number") dEnginesRevision = data.revision;
    const savedEng = data?.engine;
    setAgentsPanelMode("none");
    if (savedEng) {
      dSelectedAgentId = savedEng.id;
      dAgentModelDraft = modelDraftFromEngine(savedEng, dEnginesRevision);
    }
    showToast(t("engToastSaved", { name: savedEng?.name || payload.name }));
  } catch (err) {
    const msg = extractToolError(null, err) || "Unavailable";
    dCustomEngineDraft.error = msg;
    showToast(t("engToastFailed", { msg }), true);
  } finally {
    dCustomEngineDraft.saving = false;
    renderActiveAgentsOrOrch();
  }
}

async function deleteDashboardCustomEngine(engineId: string): Promise<void> {
  const expectedRev = dEnginesRevision;
  const target = dEnginesData.find((e) => e.id === engineId);
  const label = target ? engineDisplayLabel(target.id, dEnginesData) : engineId;
  const ok = await confirmDialog({
    title: t("engDeleteConfirmTitle"),
    message: t("engDeleteConfirmMsg", { name: label }),
    confirmLabel: t("engBtnDelete"),
    cancelLabel: t("engBtnCancel"),
    tone: "danger",
  });
  if (!ok) return;
  piAgentBusy = true;
  renderActiveAgentsOrOrch();
  try {
    const args: Record<string, unknown> = { action: "engine_delete", engine_id: engineId };
    if (expectedRev !== null) args.expected_revision = expectedRev;
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_PI_AGENT, arguments: args });
    const toolErr = extractToolError(res);
    if (toolErr) {
      showToast(t("engToastFailed", { msg: toolErr }), true);
      return;
    }
    const data = extractStructuredPayload<PiAgentActionPayload>(res);
    if (data && !data.ok) {
      showToast(t("engToastFailed", { msg: data.error || data.message || "error" }), true);
      return;
    }
    if (Array.isArray(data?.engines)) dEnginesData = data.engines;
    if (typeof data?.revision === "number") dEnginesRevision = data.revision;
    if (dSelectedAgentId === engineId) {
      dSelectedAgentId = "codex";
      dAgentModelDraft = createEmptyAgentsModelDraft();
    }
    showToast(t("engToastDeleted", { name: label }));
  } catch (err) {
    showToast(t("engToastFailed", { msg: extractToolError(null, err) || "Unavailable" }), true);
  } finally {
    piAgentBusy = false;
    renderActiveAgentsOrOrch();
  }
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
  if (target.id === "d-slim-codex-runtime") {
    void saveDashboardPrefs({ slim_codex_runtime: (target as HTMLInputElement).checked }, { accountOnly: true });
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
  if (activeTab !== "orchestration" && activeTab !== "agents") return;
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
  if (target.id === "d-prof-base") {
    profileCreatorBaseId = target.value;
    return;
  }
  if (target.id === "d-default-profile") {
    const nextProf = normalizeDefaultProfile(target.value);
    draftPrefs.default_profile = nextProf;
    if (nextProf !== "auto") inspectedProfileId = nextProf;
    renderOrchestration();
    void saveDashboardPrefs({ default_profile: nextProf }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (target instanceof HTMLInputElement && target.id === "d-agents-import-file") {
    const file = target.files?.[0];
    if (file) {
      void file.text().then((text) => {
        dAgentsImport.jsonText = text;
        invalidateAgentsImportPreview(dAgentsImport);
        dAgentsImport.error = null;
        renderAgentsTab();
      });
    }
    return;
  }
  if (target instanceof HTMLSelectElement && target.id === "d-agent-test-model") {
    dAgentTestModel = target.value;
    return;
  }
  if (target.id === "d-agents-import-json") {
    dAgentsImport.jsonText = (target as unknown as HTMLTextAreaElement).value;
    invalidateAgentsImportPreview(dAgentsImport);
    return;
  }
  if (target instanceof HTMLSelectElement && target.dataset.stageEngine) {
    const stage = target.dataset.stageEngine as StageKey;
    const nextEid = target.value.trim().toLowerCase();
    const curMap = { ...normalizeStageBindings(draftPrefs.stage_bindings) };
    if (nextEid) curMap[stage] = { engine_id: nextEid };
    else delete curMap[stage];
    draftPrefs.stage_bindings = curMap;
    renderOrchestration();
    void saveDashboardPrefs(
      { stage_bindings: { [stage]: nextEid ? { engine_id: nextEid } : null } },
      { toastOnSuccess: t("stageBindingSavedToast") },
    );
    return;
  }
  if (target instanceof HTMLSelectElement && (target.dataset.stageModel || target.dataset.stageEffort)) {
    const stage = (target.dataset.stageModel || target.dataset.stageEffort) as StageKey;
    const effEngine = target.dataset.stageEffEngine || normalizeExecutionEngine(draftPrefs.execution_engine);
    const curMap = { ...normalizeStageBindings(draftPrefs.stage_bindings) };
    const existing = curMap[stage];
    const useStageBinding = isIndependentEngine(effEngine, dEnginesData) || Boolean(existing);
    if (useStageBinding) {
      const nextEntry = { ...(existing || {}) };
      if (target.dataset.stageModel) {
        const val = target.value.trim();
        if (val) nextEntry.model = val;
        else delete nextEntry.model;
      } else {
        const val = target.value.trim().toLowerCase();
        if (val) nextEntry.reasoning_effort = val;
        else delete nextEntry.reasoning_effort;
      }
      const isEmpty = !nextEntry.engine_id && !nextEntry.model && !nextEntry.reasoning_effort;
      if (isEmpty) delete curMap[stage];
      else curMap[stage] = nextEntry;
      draftPrefs.stage_bindings = curMap;
      renderOrchestration();
      void saveDashboardPrefs(
        { stage_bindings: { [stage]: isEmpty ? null : nextEntry } },
        { toastOnSuccess: t("stageBindingSavedToast") },
      );
      return;
    }
  }
  if (target instanceof HTMLSelectElement && target.dataset.profOvPid && target.dataset.profOvKey) {
    const pid = target.dataset.profOvPid.trim();
    const key = target.dataset.profOvKey.trim() as keyof ProfileModelOverrideEntry;
    const val = target.value.trim();
    const profObj = domainProfiles.find((p) => p.id === pid);
    const baseWf = resolveEffectiveTwoStage(profObj, null);
    const nextMap = { ...normalizeProfileModelOverrides(draftPrefs.profile_model_overrides) };
    const entry: ProfileModelOverrideEntry = { ...(nextMap[pid] || {}) };
    const defaultValMap: Record<keyof ProfileModelOverrideEntry, string> = {
      design_agy_model: baseWf.design.agy_model,
      design_codex_model: baseWf.design.codex_model,
      design_codex_effort: baseWf.design.codex_effort,
      execute_codex_model: baseWf.delivery.codex_model,
      execute_codex_effort: baseWf.delivery.codex_effort,
      review_agy_model: baseWf.delivery.review_agy_model,
      review_codex_model: baseWf.delivery.review_codex_model,
      review_codex_effort: baseWf.delivery.review_codex_effort,
    };
    const patchEntry: Record<string, string> = {};
    if (val === defaultValMap[key]) {
      delete entry[key];
      patchEntry[key] = "";
    } else {
      entry[key] = val;
      patchEntry[key] = val;
    }
    const effortPairMap: Partial<Record<keyof ProfileModelOverrideEntry, keyof ProfileModelOverrideEntry>> = {
      design_codex_model: "design_codex_effort",
      execute_codex_model: "execute_codex_effort",
      review_codex_model: "review_codex_effort",
    };
    const pairedEffKey = effortPairMap[key];
    if (pairedEffKey) {
      const sup = getOrchSupportedEfforts(val);
      const curEff = entry[pairedEffKey] || defaultValMap[pairedEffKey];
      if (!sup.includes(curEff)) {
        const nextEff = sup[0] || "high";
        if (nextEff === defaultValMap[pairedEffKey]) {
          delete entry[pairedEffKey];
          patchEntry[pairedEffKey] = "";
        } else {
          entry[pairedEffKey] = nextEff;
          patchEntry[pairedEffKey] = nextEff;
        }
      }
    }
    if (Object.keys(entry).length > 0) nextMap[pid] = entry;
    else delete nextMap[pid];
    draftPrefs.profile_model_overrides = nextMap;
    renderOrchestration();
    void saveDashboardPrefs(
      { profile_model_overrides: { [pid]: Object.keys(entry).length > 0 ? patchEntry : null } },
      { toastOnSuccess: t("twoStageSavedToast", { name: profileShortLabel(pid, profObj) }) },
    );
    return;
  }
  if (target.id.startsWith("d-eng-")) {
    syncOrchDraftFromDom();
    return;
  }
  if (activeTab === "agents") return;
  renderOrchestration();
});

root.addEventListener("input", (event) => {
  const target = event.target as HTMLElement | null;
  if (!target) return;
  if (target.id === "d-agent-model-search") {
    const inp = target as HTMLInputElement;
    const pos = inp.selectionStart;
    dAgentModelDraft.searchQuery = inp.value;
    renderAgentsTab();
    const restored = document.getElementById("d-agent-model-search") as HTMLInputElement | null;
    if (restored) {
      restored.focus();
      if (pos !== null) restored.setSelectionRange(pos, pos);
    }
    return;
  }
  if (target.id === "d-agent-model-manual-input") {
    dAgentModelDraft.manualInput = (target as HTMLInputElement).value;
    return;
  }
  if (target.id === "d-agent-quick-desc") {
    dAgentQuickAdd.desc = (target as HTMLTextAreaElement).value;
    const clr = document.getElementById("d-agent-quick-clear") as HTMLButtonElement | null;
    if (clr) clr.hidden = !dAgentQuickAdd.desc.trim();
    return;
  }
  if (target.id === "d-agents-import-json") {
    dAgentsImport.jsonText = (target as HTMLTextAreaElement).value;
    invalidateAgentsImportPreview(dAgentsImport);
    return;
  }
  if (target.id.startsWith("d-eng-")) {
    syncOrchDraftFromDom();
    return;
  }
  if (activeTab !== "orchestration") return;
  if (
    target.id === "d-cond-reserve" ||
    target.closest(".rc-builder")
  ) {
    syncOrchDraftFromDom();
    const hadBar = Boolean(document.querySelector(".fg-sticky-bar"));
    const needsBar = isOrchLeftDirty() || isOrchRightDirty();
    if (hadBar !== needsBar) {
      const selStart = (target as HTMLInputElement).selectionStart;
      const selId = target.id;
      renderOrchestration();
      if (selId) {
        const restored = document.getElementById(selId) as HTMLInputElement | null;
        if (restored) {
          restored.focus();
          if (selStart !== null && restored.type === "text") {
            restored.setSelectionRange(selStart, selStart);
          }
        }
      }
    }
  }
});

document.addEventListener("keydown", (event) => {
  if (activeTab !== "agents") return;
  const target = event.target as HTMLElement | null;
  if (event.key === "Enter" && target?.id === "d-agent-model-manual-input") {
    event.preventDefault();
    if (addManualModelsToDraft(dSelectedAgentId)) {
      const restored = document.getElementById("d-agent-model-manual-input") as HTMLInputElement | null;
      restored?.focus();
    }
    return;
  }
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && target?.id === "d-agent-quick-desc") {
    event.preventDefault();
    void launchDashboardAgentSkill();
    return;
  }
  if (event.key === "Escape" && dAgentsPanel !== "none") {
    event.preventDefault();
    setAgentsPanelMode("none");
    renderAgentsTab();
  }
});
