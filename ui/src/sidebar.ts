import "./zod-csp.js";
import { App } from "@modelcontextprotocol/ext-apps";
import { AGY_ACCOUNTS_CSS, AgyAccountsController } from "./agy-accounts.js";
import {
  AGENT_CREATOR_SLASH_COMMAND,
  PROFILE_CREATOR_SLASH_COMMAND,
  arbitrateSidebarForegroundEvents,
  captureConfigSyncSnapshot,
  composeModelContextBlocks,
  decideModelContextAction,
  decideSidebarActivationSync,
  decideSidebarAutoEnableOnOpen,
  decideSidebarStatusSync,
  isAgentCreatorDraftActive,
  isCodexQuotaKnownUnavailable,
  isProfileCreatorDraftActive,
  normalizeSidebarActivation,
  normalizeSidebarInvocation,
  normalizeSidebarSync,
  normalizeSidebarView,
  updatePendingConfigSync,
  type AgentCreatorDraftState,
  type PendingConfigSyncState,
  type ProfileCreatorDraftState,
  type SidebarInvocationEvent,
  type SidebarViewEvent,
} from "./context-sync.js";
import { QUOTA_DECISIONS_CSS, QuotaDecisionsController } from "./quota-decisions.js";
import { onLangChange, t, toggleLang } from "./i18n.js";
import { ICONS } from "./icons.js";
import { renderLightMarkdown } from "./markdown.js";
import { sessionWave } from "./session-wave.js";
import {
  ORCH_UI_CSS,
  formatSessionContextText,
  profileDisplayLabel,
  profileShortLabel,
  formatGlobalRulesActionToast,
  renderOrchestrationCockpit,
  renderSidebarReadyCard,
  resolveEffectiveTwoStage,
} from "./orchestration-ui.js";
import { ParticleOrb, resolveOrbPhase, type OrbState } from "./particle-orb.js";
import {
  PROGRESS_UI_CSS,
  computeProgressSignature,
  formatDisplayPrompt,
  formatInlineActivitySummary,
  formatTokensWithScope,
  renderCallProgressBlock,
  renderCallStepsBlock,
  renderTaskRoleChip,
  resolveHonestActionCount,
} from "./progress-ui.js";
import { formatPublicToolName, MCP_TOOLS } from "./tool-names.js";
import {
  APP_VERSION,
  applyThemeFromContext,
  assembleVerifiedHotReloadBundle,
  cacheHitRate,
  clampQuotaRaw,
  confirmDialog,
  collectWarmupDraftFromDom,
  copyWithFeedback,
  DEFAULT_CODEX_FALLBACK_MODEL,
  DEFAULT_REASONING_EFFORTS,
  defaultConditionForMetric,
  effortToneClass,
  engineDisplayLabel,
  engineShortBadgeLabel,
  escapeHtml,
  extractStructuredPayload,
  extractToolError,
  flashCopyButton,
  formatClockTime,
  formatDuration,
  formatCompactMonthDayTime,
  formatQuotaPct,
  formatQuotaWindowShort,
  formatQuotaWindowTitle,
  formatRelativeAge,
  formatResetCreditExpiry,
  formatTokens,
  FROSTED_BASE_CSS,
  GITHUB_REPO_URL,
  inspectHotReloadFirstChunk,
  installInFlightToolQueue,
  isAnyStageCodexPool,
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
  normalizeStageBindings,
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
  renderMiniRingSvg,
  renderResetScenarioBuilder,
  resolvePhaseBadgeLabel,
  resolvePhaseColor,
  resolvePhaseTitle,
  resolveUpdateReminderKey,
  shouldShowUpdateReminder,
  formatCountdownShort,
  formatShortDateTime,
  formatTiboMatchExcerpt,
  renderTiboInsightsCard,
  renderTiboLastResetBadge,
  renderTiboSaysBadge,
  sanitizeTiboExternalUrl,
  resolveQuotaTone,
  saveScopedPendingRedeemKey,
  setElementHtmlIfChanged,
  shortCwd,
  showToast,
  sortResetConditionsByPriority,
  sortResetScenariosByPriority,
  syncResetScenariosFromDom,
  triggerButtonSpin,
  type AccountPoolPayload,
  type ChangedFile,
  type ConsumeResetCreditPayload,
  type DailyWarmupConfig,
  type DomainProfilePayload,
  type EngineSummaryPayload,
  type EngineTestResultPayload,
  type StageKey,
  type GlobalRulesPayload,
  type HotReloadChunkPayload,
  type PiAgentActionPayload,
  type PiAgentStatusPayload,
  type ModelListPayload,
  type ProfileModelOverrideEntry,
  type QuotaPayload,
  type QuotaWindow,
  type ResetCreditMetric,
  type SidebarSessionItem,
  type TelemetryRecord,
  type TelemetrySnapshot,
  type TiboMonitorPayload,
  type UpdateStatusPayload,
  type UserPrefsPayload,
} from "./shared.js";

const DEFAULT_EFFORTS: string[] = [...DEFAULT_REASONING_EFFORTS];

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
${ORCH_UI_CSS}
${PROGRESS_UI_CSS}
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
#sb-update-alert-host:empty,
#sb-agy-alert-host:empty,
#sb-tibo-alert-host:empty,
#sb-quota-guard-host:empty,
#sb-quota-decision-host:empty,
#sb-drawer-host:empty,
#sb-view-banner-host:empty,
#sb-progress:empty,
#sb-steps:empty,
#sb-summary:empty,
#sb-prompt:empty,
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
.sb-update-alert {
  display: grid; gap: 6px; padding: 8px 10px; border-radius: 10px;
  border: 1px solid color-mix(in srgb, #6366f1 38%, var(--fg-border));
  background: linear-gradient(125deg, color-mix(in srgb, #2563eb 8%, var(--fg-surface)), color-mix(in srgb, #7c3aed 8%, var(--fg-surface)));
  box-shadow: 0 1px 4px color-mix(in srgb, #4f46e5 10%, transparent);
}
[data-theme="dark"] .sb-update-alert {
  border-color: color-mix(in srgb, #818cf8 42%, var(--fg-border));
  background: linear-gradient(125deg, color-mix(in srgb, #3b82f6 14%, var(--fg-surface)), color-mix(in srgb, #8b5cf6 14%, var(--fg-surface)));
}
.sb-update-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 6px; }
.sb-update-title {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold);
  color: color-mix(in srgb, #4f46e5 86%, var(--fg-text));
  min-width: 0;
}
[data-theme="dark"] .sb-update-title { color: #a5b4fc; }
.sb-update-dot {
  width: 6px; height: 6px; border-radius: 50%; flex: none;
  background: #10b981;
  box-shadow: 0 0 0 2.5px color-mix(in srgb, #10b981 24%, transparent);
}
.sb-update-close {
  flex: none; width: 20px; height: 20px; padding: 0; border: 0; border-radius: 6px;
  background: transparent; color: var(--fg-muted); cursor: pointer;
  display: grid; place-items: center; font-size: 14px; line-height: 1;
  transition: background 140ms ease, color 140ms ease;
}
.sb-update-close:hover { background: color-mix(in srgb, var(--fg-text) 10%, transparent); color: var(--fg-text); }
.sb-update-meta { font-size: var(--fg-fs-xs); color: var(--fg-muted); line-height: 1.4; }
.sb-update-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.sb-update-actions .btn { height: 24px; padding: 0 9px; font-size: var(--fg-fs-xs); }
.sb-update-actions .btn-update-brand {
  background: linear-gradient(110deg, #2563eb, #7c3aed); color: #ffffff; border-color: transparent;
}
.sb-update-actions .btn-update-brand:hover:not(:disabled) { filter: brightness(1.07); }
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
.sb-tibo-alert.is-signal {
  border-color: color-mix(in srgb, var(--fg-warn) 48%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 9%, var(--fg-surface));
}
.sb-tibo-head {
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
}
.sb-tibo-tag {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-accent);
}
.sb-tibo-alert.is-inferred .sb-tibo-tag { color: var(--fg-ok); }
.sb-tibo-alert.is-signal .sb-tibo-tag { color: var(--fg-warn); }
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
@keyframes sbCodexAuroraFlow {
  0% { background-position: 0% 50%, 0% 50%; }
  50% { background-position: 100% 50%, 100% 50%; }
  100% { background-position: 0% 50%, 0% 50%; }
}
@keyframes sbCodexTrackFlow {
  0% { background-position: 0% 50%; }
  50% { background-position: 100% 50%; }
  100% { background-position: 0% 50%; }
}
.sb-codex-toggle {
  position: relative;
  display: inline-flex; align-items: center; gap: 6px;
  height: 26px; padding: 0 7px 0 10px; border-radius: 999px;
  border: 1.5px solid transparent;
  background-image:
    linear-gradient(125deg, color-mix(in srgb, var(--fg-surface) 92%, #eef2ff), color-mix(in srgb, var(--fg-surface-2) 94%, #f5f3ff)),
    linear-gradient(115deg, #6366f1, #8b5cf6, #06b6d4, #10b981, #6366f1);
  background-origin: border-box;
  background-clip: padding-box, border-box;
  background-size: 100% 100%, 240% 240%;
  box-shadow:
    0 1px 4px color-mix(in srgb, #6366f1 16%, transparent),
    inset 0 1px 0 color-mix(in srgb, #fff 55%, transparent);
  color: var(--fg-text); font-family: var(--fg-sans); font-size: var(--fg-fs-xs);
  font-weight: var(--fg-w-semibold); line-height: 1; cursor: pointer; white-space: nowrap;
  transition: transform 160ms ease, box-shadow 200ms ease, filter 180ms ease;
}
.sb-codex-toggle > span:first-child {
  background: linear-gradient(105deg, #4f46e5 0%, #7c3aed 52%, #0891b2 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  letter-spacing: 0.01em;
}
[data-theme="dark"] .sb-codex-toggle {
  background-image:
    linear-gradient(125deg, color-mix(in srgb, var(--fg-surface) 88%, #1e1b4b), color-mix(in srgb, var(--fg-surface-2) 90%, #172554)),
    linear-gradient(115deg, #818cf8, #c084fc, #22d3ee, #34d399, #818cf8);
  box-shadow:
    0 1px 8px color-mix(in srgb, #818cf8 22%, transparent),
    inset 0 1px 0 rgba(255, 255, 255, 0.08);
}
[data-theme="dark"] .sb-codex-toggle > span:first-child {
  background: linear-gradient(105deg, #a5b4fc 0%, #d8b4fe 52%, #67e8f9 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.sb-codex-toggle:hover:not(:disabled) {
  transform: translateY(-0.5px);
  animation: sbCodexAuroraFlow 4.2s ease infinite;
  box-shadow:
    0 2px 10px color-mix(in srgb, #6366f1 28%, transparent),
    0 0 14px color-mix(in srgb, #06b6d4 18%, transparent),
    inset 0 1px 0 color-mix(in srgb, #fff 60%, transparent);
}
.sb-codex-toggle:active:not(:disabled) { transform: translateY(0); }
.sb-codex-toggle:disabled { opacity: 0.6; cursor: wait; }
.sb-codex-toggle.is-on {
  background-image:
    linear-gradient(120deg, color-mix(in srgb, #10b981 14%, var(--fg-surface)), color-mix(in srgb, #06b6d4 12%, var(--fg-surface)), color-mix(in srgb, #8b5cf6 14%, var(--fg-surface))),
    linear-gradient(115deg, #10b981, #06b6d4, #3b82f6, #8b5cf6, #ec4899, #10b981);
  background-size: 220% 220%, 280% 280%;
  animation: sbCodexAuroraFlow 5.5s linear infinite;
  box-shadow:
    0 2px 12px color-mix(in srgb, #06b6d4 28%, transparent),
    0 0 16px color-mix(in srgb, #8b5cf6 22%, transparent),
    inset 0 1px 0 color-mix(in srgb, #fff 55%, transparent);
}
.sb-codex-toggle.is-on > span:first-child {
  background: linear-gradient(100deg, #059669 0%, #0284c7 48%, #7c3aed 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
[data-theme="dark"] .sb-codex-toggle.is-on {
  background-image:
    linear-gradient(120deg, color-mix(in srgb, #10b981 20%, var(--fg-surface)), color-mix(in srgb, #06b6d4 18%, var(--fg-surface)), color-mix(in srgb, #8b5cf6 22%, var(--fg-surface))),
    linear-gradient(115deg, #34d399, #22d3ee, #60a5fa, #c084fc, #f472b6, #34d399);
  box-shadow:
    0 2px 14px color-mix(in srgb, #22d3ee 32%, transparent),
    0 0 18px color-mix(in srgb, #c084fc 28%, transparent),
    inset 0 1px 0 rgba(255, 255, 255, 0.14);
}
[data-theme="dark"] .sb-codex-toggle.is-on > span:first-child {
  background: linear-gradient(100deg, #6ee7b7 0%, #67e8f9 48%, #e9d5ff 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.sb-codex-toggle[data-quota-unavailable="1"] {
  animation: none;
  background-image:
    linear-gradient(125deg, color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface)), var(--fg-surface-2)),
    linear-gradient(115deg, var(--fg-warn), var(--fg-err));
  box-shadow: 0 1px 5px color-mix(in srgb, var(--fg-warn) 18%, transparent);
}
.sb-codex-toggle[data-quota-unavailable="1"] > span:first-child {
  background: none;
  color: var(--fg-warn);
}
.sb-codex-track {
  position: relative; width: 28px; height: 15px; border-radius: 999px; flex: none;
  background: linear-gradient(120deg, color-mix(in srgb, #6366f1 28%, var(--fg-border-strong)), color-mix(in srgb, #8b5cf6 24%, var(--fg-border-strong)));
  box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.16);
  transition: background 180ms ease, box-shadow 180ms ease;
}
.sb-codex-toggle.is-on .sb-codex-track {
  background: linear-gradient(110deg, #10b981 0%, #06b6d4 45%, #6366f1 78%, #a855f7 100%);
  background-size: 200% 200%;
  animation: sbCodexTrackFlow 4s ease infinite;
  box-shadow:
    inset 0 1px 2px rgba(0, 0, 0, 0.14),
    0 0 8px color-mix(in srgb, #06b6d4 48%, transparent);
}
.sb-codex-thumb {
  position: absolute; top: 2px; left: 2px; width: 11px; height: 11px; border-radius: 50%;
  background: radial-gradient(circle at 35% 30%, #ffffff 0%, #f1f5f9 100%);
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.28);
  transition: transform 180ms cubic-bezier(.22, 1, .36, 1), box-shadow 180ms ease;
}
.sb-codex-toggle.is-on .sb-codex-thumb {
  transform: translateX(13px);
  box-shadow: 0 0 7px rgba(255, 255, 255, 0.9), 0 1px 3px rgba(0, 0, 0, 0.25);
}
@media (prefers-reduced-motion: reduce) {
  .sb-codex-toggle,
  .sb-codex-toggle:hover:not(:disabled),
  .sb-codex-toggle.is-on,
  .sb-codex-toggle.is-on .sb-codex-track {
    animation: none;
  }
}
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
@container (max-width: 590px) {
  .sb-group-main .sb-chip-elastic { display: none; }
}
@container (max-width: 485px) {
  .sb-group-main .sb-chip-autonomy { display: none; }
}
@container (max-width: 470px) {
  .sb-group-main:has(.sb-chip-cm) .sb-chip-secondary { display: none; }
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
.sb-accounts-group .sb-chip:not(.is-on):not(.is-off):not(.is-custom):not(.is-warn):not(.is-err):not(.is-q-ok):not(.is-q-info):not(.is-q-warn):not(.is-q-err) {
  background: var(--fg-surface-2);
}
.sb-chip.is-q-ok {
  color: var(--fg-ok);
  background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 32%, transparent);
  font-weight: var(--fg-w-semibold);
}
.sb-chip.is-q-info {
  color: var(--fg-info);
  background: color-mix(in srgb, var(--fg-info) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-info) 32%, transparent);
  font-weight: var(--fg-w-semibold);
}
.sb-chip.is-q-warn {
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 38%, transparent);
  font-weight: var(--fg-w-semibold);
}
.sb-chip.is-q-err {
  color: var(--fg-err);
  background: color-mix(in srgb, var(--fg-err) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-err) 42%, transparent);
  font-weight: var(--fg-w-semibold);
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
.sb-chip.is-global {
  color: var(--fg-ok);
  background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 32%, transparent);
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

.sb-exec-panel {
  --sb-blue: #2563eb;
  --sb-violet: #7c3aed;
  --sb-brand: #4f46e5;
  --sb-emerald: #10b981;
  --sb-success: #059669;
  --sb-phase: #6366f1;
  --sb-wave-a: var(--sb-blue);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--sb-emerald);
  --sb-signal: color-mix(in srgb, var(--sb-brand) 78%, var(--fg-text));
  --sb-tint: color-mix(in srgb, var(--sb-blue) 8%, var(--fg-surface));
  flex: 0 0 auto; display: flex; flex-direction: column; gap: 8px;
  padding: 10px 11px; border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--sb-brand) 16%, var(--fg-border));
  background:
    linear-gradient(148deg, color-mix(in srgb, var(--sb-blue) 4.5%, var(--fg-surface)), color-mix(in srgb, var(--sb-violet) 3.5%, var(--fg-surface)) 42%, transparent 155px),
    var(--fg-surface);
  min-width: 0;
  font-variant-numeric: tabular-nums;
}
[data-theme="dark"] .sb-exec-panel {
  --sb-blue: #60a5fa;
  --sb-violet: #a78bfa;
  --sb-brand: #818cf8;
  --sb-emerald: #34d399;
  --sb-success: #34d399;
  --sb-signal: color-mix(in srgb, var(--sb-brand) 74%, #ffffff);
  --sb-tint: color-mix(in srgb, var(--sb-blue) 14%, var(--fg-surface));
}
.sb-exec-head {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 6px 8px; padding-bottom: 7px; border-bottom: 1px solid color-mix(in srgb, var(--sb-brand) 12%, var(--fg-border));
}
.sb-exec-head-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.sb-exec-head-right { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; margin-left: auto; }
.sb-exec-head .btn {
  height: 22px; padding: 0 7px; border-radius: 6px; font-size: 11px; font-weight: var(--fg-w-medium);
}
.sb-exec-title { font-size: 12.5px; font-weight: var(--fg-w-semibold); color: var(--fg-text); letter-spacing: 0.01em; }
.sb-task-tags {
  display: flex; align-items: center; flex-wrap: nowrap; gap: 5px;
  margin-top: -2px; min-width: 0;
}
.sb-task-tags:empty { display: none; }
.sb-session-crumb {
  flex: 1 1 0;
  display: inline-flex; align-items: center; gap: 5px; min-width: 0;
  font-size: 11.5px; font-weight: var(--fg-w-medium); color: var(--fg-muted);
}
.sb-session-crumb-dot {
  width: 6px; height: 6px; border-radius: 50%; flex: none;
  background: var(--sb-brand);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--sb-brand) 20%, transparent);
}
.sb-session-crumb-dot.is-ok {
  background: var(--sb-emerald);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--sb-emerald) 22%, transparent);
}
.sb-session-crumb-dot.is-warn { background: var(--fg-warn); box-shadow: 0 0 0 2px color-mix(in srgb, var(--fg-warn) 22%, transparent); }
.sb-session-crumb-dot.is-err { background: var(--fg-err); box-shadow: 0 0 0 2px color-mix(in srgb, var(--fg-err) 22%, transparent); }
.sb-session-crumb-dot.is-muted { background: var(--fg-muted); box-shadow: none; }
.sb-session-crumb-text {
  min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

/* Brand-unified Hero Signal Card (derived from assets/logo.svg: Blue -> Violet glass + Emerald status node) */
.sb-hero.signal-row {
  position: relative;
  display: flex; flex-direction: column;
  overflow: hidden;
  border-radius: 12px;
  color: var(--sb-signal);
  background:
    linear-gradient(112deg, color-mix(in srgb, var(--sb-blue) 10%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-brand) 4.5%, var(--fg-surface)) 50%, color-mix(in srgb, var(--sb-violet) 11%, var(--fg-surface)) 100%);
  border: 1px solid color-mix(in srgb, var(--sb-brand) 26%, var(--fg-border));
  box-shadow: inset 0 1px 0 color-mix(in srgb, #ffffff 55%, transparent);
  min-width: 0;
}
[data-theme="dark"] .sb-hero.signal-row {
  background:
    linear-gradient(112deg, color-mix(in srgb, var(--sb-blue) 15%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-brand) 9%, var(--fg-surface)) 50%, color-mix(in srgb, var(--sb-violet) 16%, var(--fg-surface)) 100%);
  border-color: color-mix(in srgb, var(--sb-brand) 34%, var(--fg-border));
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
}
.sb-hero.signal-row[data-phase="completed"] {
  --sb-wave-a: var(--sb-blue);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--sb-emerald);
  color: color-mix(in srgb, var(--sb-success) 72%, var(--fg-text));
  border-color: color-mix(in srgb, var(--sb-brand) 24%, color-mix(in srgb, var(--sb-emerald) 16%, var(--fg-border)));
}
[data-theme="dark"] .sb-hero.signal-row[data-phase="completed"] {
  color: color-mix(in srgb, var(--sb-emerald) 78%, #ffffff);
}
.sb-hero.signal-row[data-phase="thinking"],
.sb-hero.signal-row[data-phase="connecting"],
.sb-hero.signal-row[data-phase="coding"] {
  --sb-wave-a: var(--sb-blue);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--sb-blue);
  color: var(--sb-brand);
  border-color: color-mix(in srgb, var(--sb-blue) 42%, var(--sb-violet));
  box-shadow:
    inset 0 1px 0 color-mix(in srgb, #ffffff 60%, transparent),
    0 2px 10px color-mix(in srgb, var(--sb-brand) 12%, transparent);
}
.sb-hero.signal-row[data-phase="executing"] {
  --sb-wave-a: var(--sb-blue);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--fg-warn);
  color: color-mix(in srgb, var(--fg-warn) 84%, var(--fg-text));
  border-color: color-mix(in srgb, var(--fg-warn) 34%, color-mix(in srgb, var(--sb-violet) 26%, var(--fg-border)));
}
.sb-hero.signal-row[data-phase="failed"] {
  --sb-wave-a: var(--fg-err);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--fg-err);
  color: var(--fg-err);
  background: linear-gradient(112deg, color-mix(in srgb, var(--fg-err) 9%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-violet) 6%, var(--fg-surface)) 100%);
  border-color: color-mix(in srgb, var(--fg-err) 36%, var(--fg-border));
}
.sb-hero.signal-row[data-phase="waiting_reset"] {
  --sb-wave-a: var(--fg-warn);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--fg-warn);
  color: var(--fg-warn);
  background: linear-gradient(112deg, color-mix(in srgb, var(--fg-warn) 9%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-violet) 6%, var(--fg-surface)) 100%);
  border-color: color-mix(in srgb, var(--fg-warn) 36%, var(--fg-border));
}
.sb-hero.signal-row[data-phase="handed_back"] {
  --sb-wave-a: var(--fg-info);
  --sb-wave-b: var(--sb-violet);
  --sb-wave-node: var(--fg-info);
  color: var(--fg-info);
  border-color: color-mix(in srgb, var(--fg-info) 36%, var(--fg-border));
}
.sb-hero.signal-row[data-phase="idle"],
.sb-hero.signal-row[data-phase="cancelled"] {
  --sb-wave-a: color-mix(in srgb, var(--sb-blue) 52%, var(--fg-muted));
  --sb-wave-b: color-mix(in srgb, var(--sb-violet) 52%, var(--fg-muted));
  --sb-wave-node: var(--fg-muted);
  color: var(--fg-muted);
  background: linear-gradient(112deg, color-mix(in srgb, var(--sb-blue) 5%, var(--fg-surface)) 0%, color-mix(in srgb, var(--sb-violet) 5%, var(--fg-surface)) 100%);
  border-color: color-mix(in srgb, var(--sb-brand) 16%, var(--fg-border));
}
.signal-row .session-wave {
  position: absolute; top: 0; right: 0;
  height: 100%; width: 68%;
  pointer-events: none; z-index: 0; opacity: 0.85;
  mask-image: linear-gradient(90deg, transparent, black 38%);
  -webkit-mask-image: linear-gradient(90deg, transparent, black 38%);
}
.sb-hero.signal-row[data-phase="idle"] .session-wave,
.sb-hero.signal-row[data-phase="cancelled"] .session-wave { opacity: 0.42; }
[data-theme="dark"] .signal-row .session-wave { opacity: 0.72; }
.signal-main {
  position: relative; z-index: 1;
  display: flex; align-items: center; gap: 9px;
  padding: 9px 11px 9px 9px; min-height: 46px; min-width: 0;
}
.sb-orb {
  width: 34px; height: 34px; flex: none;
  display: grid; place-items: center; border-radius: 50%;
  background: radial-gradient(circle, var(--fg-surface) 46%, color-mix(in srgb, var(--sb-brand) 9%, transparent) 66%, transparent 74%);
}
.sb-hero.signal-row[data-phase="completed"] .sb-orb {
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--sb-emerald) 24%, transparent);
}
[data-theme="dark"] .sb-orb canvas { filter: brightness(1.18); }
.signal-body {
  flex: 1; min-width: 0;
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 2.5px;
}
.sb-title-row { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; min-width: 0; }
.sb-title.signal-title {
  font-size: 13px; line-height: 1.25; font-weight: 650;
  letter-spacing: 0.01em; color: inherit;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.sb-meta {
  font-size: 11px; font-weight: var(--fg-w-semibold);
  color: color-mix(in srgb, var(--fg-text) 78%, var(--sb-brand));
  flex: none; white-space: nowrap;
  padding: 1px 6px; border-radius: 999px;
  background: color-mix(in srgb, var(--fg-surface) 74%, transparent);
  backdrop-filter: blur(4px);
}
.sb-meta:empty { display: none; }
.signal-model-row {
  display: flex; align-items: center; gap: 5px; min-width: 0;
  font-size: 11px; line-height: 1.25;
}
.signal-model-name {
  font-weight: 600;
  color: color-mix(in srgb, var(--fg-text) 88%, var(--sb-brand));
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0;
}
.signal-effort-pill {
  flex: none; font-size: 10px; line-height: 1; font-weight: 600;
  padding: 2px 6.5px; border-radius: 999px;
  color: var(--sb-brand);
  background: linear-gradient(115deg, color-mix(in srgb, var(--sb-blue) 10%, var(--fg-surface)), color-mix(in srgb, var(--sb-violet) 11%, var(--fg-surface)));
  border: 1px solid color-mix(in srgb, var(--sb-brand) 26%, transparent);
  white-space: nowrap;
}
@media (prefers-reduced-motion: no-preference) {
  .signal-row[data-live="true"] .session-wave .wave-strands {
    animation: sb-wave-drift 4.5s ease-in-out infinite alternate;
  }
  .signal-row[data-live="true"] .session-wave .wave-dots {
    animation: sb-wave-drift 3.2s ease-in-out infinite alternate-reverse;
  }
  .signal-row[data-live="true"] .session-wave .wave-node-halo {
    animation: sb-pulse 1.8s ease-in-out infinite;
  }
}
@keyframes sb-wave-drift { to { transform: translateX(-18px); } }

/* Flat, unboxed multi-turn round switcher strip */
.sb-turn-strip {
  display: grid; gap: 6px;
  padding: 2px 0 8px;
  border-bottom: 1px solid color-mix(in srgb, var(--sb-brand) 12%, var(--fg-border));
  min-width: 0;
}
.sb-turn-strip[hidden] { display: none !important; }
.sb-turn-meta {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 4px 8px; font-size: 11px; color: var(--fg-muted);
}
.sb-turn-meta-right {
  display: inline-flex; align-items: center; gap: 6px; margin-left: auto;
}
.sb-return-live {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 1.5px 7px; border-radius: 999px;
  font: 600 10.5px/1.25 var(--fg-sans);
  color: var(--sb-brand);
  background: linear-gradient(115deg, color-mix(in srgb, var(--sb-blue) 11%, var(--fg-surface)), color-mix(in srgb, var(--sb-violet) 11%, var(--fg-surface)));
  border: 1px solid color-mix(in srgb, var(--sb-brand) 34%, transparent);
  cursor: pointer;
}
.sb-return-live:hover { filter: brightness(1.04); }
.sb-turn-chips { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; min-width: 0; }
.sb-turn-chip {
  display: inline-flex; align-items: center; gap: 3.5px;
  padding: 2px 7px; border-radius: 7px;
  border: 1px solid color-mix(in srgb, var(--fg-border) 90%, transparent);
  background: transparent; color: var(--fg-muted);
  font: 600 11px/1.3 var(--fg-mono); cursor: pointer;
  transition: border-color 140ms ease, background 140ms ease, color 140ms ease;
}
.sb-turn-chip:hover { color: var(--fg-text); border-color: color-mix(in srgb, var(--sb-brand) 36%, var(--fg-border)); background: var(--fg-surface-2); }
.sb-turn-chip.is-selected {
  color: var(--sb-brand);
  border-color: color-mix(in srgb, var(--sb-brand) 48%, var(--fg-border));
  background: linear-gradient(115deg, color-mix(in srgb, var(--sb-blue) 11%, var(--fg-surface)), color-mix(in srgb, var(--sb-violet) 12%, var(--fg-surface)));
}
.sb-turn-chip .turn-src { font-family: var(--fg-sans); font-size: 10px; font-weight: 500; opacity: 0.88; }
.sb-turn-chip .turn-st { font-size: 10px; }
.sb-turn-chip.st-running .turn-st { color: var(--sb-blue); animation: sb-pulse 1.4s ease-in-out infinite; }
.sb-turn-chip.st-ok .turn-st { color: var(--sb-emerald); }
.sb-turn-chip.st-err .turn-st { color: var(--fg-err); }

/* Borderless refined prompt subtitle with logo blue->violet accent rail */
.sb-prompt-quote {
  position: relative;
  padding: 1px 0 1px 10px;
  min-width: 0;
}
.sb-prompt-quote::before {
  content: "";
  position: absolute; left: 0; top: 2px; bottom: 2px; width: 2.5px; border-radius: 999px;
  background: linear-gradient(180deg, var(--sb-blue), var(--sb-violet));
  opacity: 0.72;
}
.sb-prompt-text {
  font-size: 11.5px; line-height: 1.5; color: var(--fg-muted);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; overflow-wrap: anywhere; word-break: break-word;
}

/* Execution result markdown card (Focal Surface 2, unified Blue -> Violet frosted accent) */
.session-result {
  background: linear-gradient(150deg, color-mix(in srgb, var(--sb-blue) 4%, var(--fg-surface)), color-mix(in srgb, var(--sb-violet) 4.8%, var(--fg-surface)));
  border: 1px solid color-mix(in srgb, var(--sb-brand) 20%, var(--fg-border));
  border-radius: 11px;
  padding: 9px 11px 10px;
  color: var(--fg-text);
  min-width: 0;
}
.result-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  margin-bottom: 6px;
}
.result-title {
  display: inline-flex; align-items: center; gap: 5px;
  margin: 0; font-size: 12px; font-weight: 650; line-height: 18px; color: var(--fg-text);
}
.result-title svg { color: var(--sb-violet); width: 13.5px; height: 13.5px; flex: none; }
.result-copy {
  height: 22px; padding: 0 7px; border-radius: 6px;
  font-size: 11px; gap: 3.5px; color: var(--fg-muted);
}
.result-copy svg { width: 11px; height: 11px; }
.result-body { position: relative; overflow: hidden; min-width: 0; }
.result-body.is-collapsed { max-height: 148px; }
.result-body .md-body {
  padding: 0; border: 0; background: transparent;
  font-size: 12px; line-height: 1.56; gap: 5px;
}
.result-body .md-body p { margin: 0; color: var(--fg-text); }
.result-body .md-body ul { margin: 0; padding-left: 15px; display: grid; gap: 4px; color: var(--fg-text-2, var(--fg-text)); }
.result-body .md-h { font-size: 12.5px; }
.result-fade {
  position: absolute; inset: auto 0 0 0; height: 40px;
  background: linear-gradient(to bottom, transparent, color-mix(in srgb, var(--sb-violet) 5%, var(--fg-surface)) 84%);
  pointer-events: none;
}
.result-body:not(.is-collapsed) .result-fade { display: none; }
.result-expand {
  margin-top: 6px; width: 100%; padding: 4px 8px; border-radius: 7px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--sb-brand); font: 600 11.5px/1.2 var(--fg-sans); cursor: pointer;
  transition: background 140ms ease;
}
.result-expand:hover { background: var(--fg-surface-2); }

.sb-files { display: grid; gap: 6px; padding-top: 2px; min-width: 0; }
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

/* Quiet top-bordered 3-column metrics footer */
.sb-foot {
  margin-top: 2px;
  display: grid; gap: 7px;
  padding: 9px 2px 1px;
  border-top: 1px solid color-mix(in srgb, var(--fg-border) 88%, transparent);
  font-family: var(--fg-sans); font-size: 11px; color: var(--fg-muted); min-width: 0;
}
#sb-foot:empty { display: none; }
.foot-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; min-width: 0; flex-wrap: wrap; }
.foot-left { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; min-width: 0; }
.foot-right { display: inline-flex; align-items: center; gap: 5px; margin-left: auto; }
.foot-clock {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 11.5px; font-weight: 650; color: var(--fg-text);
}
.foot-clock svg { width: 12px; height: 12px; color: var(--fg-muted); flex: none; }
.foot-pill {
  font-size: 10px; line-height: 1.25; padding: 1.5px 6px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-muted); white-space: nowrap;
}
.foot-cancel {
  height: 21px; padding: 0 8px; font-size: 10.5px; font-weight: 600; line-height: 1;
  border-radius: 6px;
  border: 1px solid color-mix(in srgb, var(--fg-err) 36%, transparent);
  background: color-mix(in srgb, var(--fg-err) 9%, transparent);
  color: var(--fg-err); cursor: pointer;
}
.foot-cancel:hover:not(:disabled) { background: color-mix(in srgb, var(--fg-err) 15%, transparent); }
.foot-grid {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px;
  padding: 2px 0;
}
.foot-stat { min-width: 0; display: grid; gap: 1px; }
.foot-stat-k { font-size: 10px; color: var(--fg-subtle); line-height: 1.15; }
.foot-stat-v {
  font-size: 11.5px; font-weight: 650; color: var(--fg-text); line-height: 1.25;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.foot-stat-v.is-ok { color: var(--fg-ok); }
.foot-stat-sub { font-size: 10px; font-weight: 500; opacity: 0.78; margin-left: 3px; }
.foot-ctx {
  font-size: 10.5px; color: var(--fg-subtle);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0;
}
.sb-foot .btn { height: 22px; padding: 0 8px; font-size: 10.5px; border-radius: 6px; }
.sb-foot-cwd { min-width: 0; overflow-wrap: anywhere; text-align: right; }

/* Floating copyable step/detail hover popover */
#sb-step-tip {
  position: fixed; z-index: 1000; box-sizing: border-box;
  max-width: min(300px, calc(100vw - 24px));
  max-height: min(240px, calc(100vh - 24px));
  overflow-y: auto; overscroll-behavior: contain;
  padding: 8px 10px; color: var(--fg-text);
  background: var(--fg-surface);
  border: 1px solid var(--fg-border-strong);
  border-radius: var(--fg-radius-sm);
  box-shadow: 0 6px 22px rgba(0, 0, 0, 0.18);
  font-size: 11.5px; line-height: 1.45; user-select: text;
  visibility: hidden; opacity: 0; transform: scale(0.98);
  transition: opacity 120ms ease, transform 120ms ease, visibility 120ms;
}
#sb-step-tip[data-open] { visibility: visible; opacity: 1; transform: scale(1); }
#sb-step-tip-text { white-space: pre-wrap; overflow-wrap: anywhere; }
#sb-step-tip button { margin-bottom: 5px; height: 21px; padding: 0 7px; font-size: 10.5px; }
@media (prefers-reduced-motion: reduce) {
  #sb-step-tip { transition: none; }
}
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
  autoCreatedTempKey?: string | null;
  pendingConfigSync?: PendingConfigSyncState;
  profileCreatorDraft?: ProfileCreatorDraftState;
  agentCreatorDraft?: AgentCreatorDraftState;
  pageBootMs?: number;
  lastSeenActivationSeq?: number;
  lastSeenSyncSeq?: number;
  lastSeenInvocationSeq?: number;
  activeDrawer: "accounts" | "agy" | "quota" | "model" | null;
  telemetryViewMode: "session" | "all";
  hasUserToggledView: boolean;
  piAgentData?: PiAgentStatusPayload | null;
  globalRulesData?: GlobalRulesPayload | null;
  reloaded?: boolean;
  disposePrevious?: () => void;
};

const hotWin = window as unknown as {
  __CODEX_SIDEBAR_HOT__?: HotSidebarState;
  __CODEX_SIDEBAR_HASH__?: string;
};
const hotState = hotWin.__CODEX_SIDEBAR_HOT__;
if (hotState) {
  delete hotWin.__CODEX_SIDEBAR_HOT__;
  try {
    hotState.disposePrevious?.();
  } catch {
    // Ignore cleanup failures from superseded sidebar generation.
  }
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

// Floating copyable hover popover for truncated steps, model names, prompts, and token details.
document.getElementById("sb-step-tip")?.remove();
const stepTipEl = document.createElement("div");
stepTipEl.id = "sb-step-tip";
stepTipEl.innerHTML = `<button type="button" class="btn btn-subtle">${ICONS.copy}<span></span></button><div id="sb-step-tip-text"></div>`;
document.body.append(stepTipEl);
const stepTipTextEl = stepTipEl.querySelector<HTMLDivElement>("#sb-step-tip-text")!;
const stepTipCopyBtn = stepTipEl.querySelector<HTMLButtonElement>("button")!;
const STEP_TIP_SELECTOR = ".signal-model-name, .prog-step-target, .md-file-pill, .foot-grid, .foot-ctx, .sb-prompt-quote";
let tipAnchor: HTMLElement | null = null;
let tipOpenTimer = 0;
let tipCloseTimer = 0;

function getStepTipDetail(anchor: HTMLElement): string {
  const label = anchor.textContent?.trim() || "";
  const detail = anchor.dataset.stepTip?.trim() || label;
  return detail !== label || anchor.scrollWidth > anchor.clientWidth || anchor.scrollHeight > anchor.clientHeight
    ? detail
    : "";
}

function hideStepTip(): void {
  window.clearTimeout(tipOpenTimer);
  window.clearTimeout(tipCloseTimer);
  tipAnchor = null;
  stepTipEl.removeAttribute("data-open");
}

function positionStepTip(anchor: HTMLElement): void {
  const rect = anchor.getBoundingClientRect();
  const width = stepTipEl.offsetWidth;
  const height = stepTipEl.offsetHeight;
  const left = Math.max(12, Math.min(rect.left, window.innerWidth - width - 12));
  const below = rect.bottom + 6;
  const top = below + height <= window.innerHeight - 12 ? below : rect.top - height - 6;
  stepTipEl.style.left = `${left}px`;
  stepTipEl.style.top = `${Math.max(12, Math.min(top, window.innerHeight - height - 12))}px`;
}

function refreshStepTip(): void {
  if (!tipAnchor) return;
  if (!tipAnchor.isConnected) {
    const oldId = tipAnchor.id || "";
    const oldKey = tipAnchor.dataset.stepKey || "";
    if (!oldId && !oldKey) {
      hideStepTip();
      return;
    }
    const matches = Array.from(root.querySelectorAll<HTMLElement>(STEP_TIP_SELECTOR)).filter((anchor) =>
      oldKey ? anchor.dataset.stepKey === oldKey : Boolean(oldId) && anchor.id === oldId,
    );
    tipAnchor = matches.length === 1 ? matches[0] : null;
  }
  if (!tipAnchor || !getStepTipDetail(tipAnchor)) {
    hideStepTip();
  } else if (stepTipEl.hasAttribute("data-open")) {
    const detail = getStepTipDetail(tipAnchor);
    if (stepTipTextEl.textContent !== detail) stepTipTextEl.textContent = detail;
    positionStepTip(tipAnchor);
  }
}

function queueStepTipClose(): void {
  window.clearTimeout(tipOpenTimer);
  window.clearTimeout(tipCloseTimer);
  tipCloseTimer = window.setTimeout(hideStepTip, 130);
}

function openStepTipForAnchor(anchor: HTMLElement, delayMs: number): void {
  if (!getStepTipDetail(anchor)) return;
  window.clearTimeout(tipCloseTimer);
  if (tipAnchor === anchor && stepTipEl.hasAttribute("data-open")) return;
  hideStepTip();
  tipAnchor = anchor;
  tipOpenTimer = window.setTimeout(() => {
    if (!tipAnchor) return;
    const detail = getStepTipDetail(tipAnchor);
    if (!detail) return;
    stepTipTextEl.textContent = detail;
    if (stepTipCopyBtn.lastElementChild) {
      stepTipCopyBtn.lastElementChild.textContent = t("sbCopyShort");
    }
    positionStepTip(tipAnchor);
    stepTipEl.setAttribute("data-open", "");
  }, delayMs);
}

root.addEventListener(
  "mouseover",
  (event) => {
    const anchor = event.target instanceof Element ? event.target.closest<HTMLElement>(STEP_TIP_SELECTOR) : null;
    if (anchor) openStepTipForAnchor(anchor, 180);
  },
  { signal: lifecycleAbort.signal },
);

root.addEventListener(
  "focusin",
  (event) => {
    const anchor = event.target instanceof Element ? event.target.closest<HTMLElement>(STEP_TIP_SELECTOR) : null;
    if (anchor) openStepTipForAnchor(anchor, 80);
  },
  { signal: lifecycleAbort.signal },
);

root.addEventListener(
  "focusout",
  (event) => {
    if (!tipAnchor) return;
    if (event.relatedTarget instanceof Node && (stepTipEl.contains(event.relatedTarget) || tipAnchor.contains(event.relatedTarget))) {
      return;
    }
    queueStepTipClose();
  },
  { signal: lifecycleAbort.signal },
);

root.addEventListener(
  "mouseout",
  (event) => {
    if (!tipAnchor || !(event.target instanceof Element)) return;
    const anchor = event.target.closest(STEP_TIP_SELECTOR);
    if (!anchor || (anchor !== tipAnchor && anchor.isConnected)) return;
    if (event.relatedTarget instanceof Node && anchor.contains(event.relatedTarget)) return;
    if (tipAnchor.matches(":hover")) return;
    queueStepTipClose();
  },
  { signal: lifecycleAbort.signal },
);

stepTipEl.addEventListener("mouseenter", () => window.clearTimeout(tipCloseTimer), { signal: lifecycleAbort.signal });
stepTipEl.addEventListener("mouseleave", queueStepTipClose, { signal: lifecycleAbort.signal });
stepTipCopyBtn.addEventListener(
  "click",
  async () => {
    await copyWithFeedback(stepTipTextEl.textContent || "", t("sbDetailsLabel"));
    flashCopyButton(stepTipCopyBtn);
  },
  { signal: lifecycleAbort.signal },
);
document.addEventListener(
  "keydown",
  (event) => {
    if (event.key === "Escape") hideStepTip();
  },
  { signal: lifecycleAbort.signal },
);
document.addEventListener(
  "scroll",
  (event) => {
    if (!(event.target instanceof Node) || !stepTipEl.contains(event.target)) hideStepTip();
  },
  { capture: true, signal: lifecycleAbort.signal },
);
window.addEventListener("resize", () => hideStepTip(), { signal: lifecycleAbort.signal });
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
  if (telemetryPollTimer !== null) {
    window.clearTimeout(telemetryPollTimer);
    telemetryPollTimer = null;
  }
  hideStepTip();
  stepTipEl?.remove();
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
let tiboReqSeq = 0;
let tiboDismissInFlight = 0;
let tiboChecking = false;
let tiboPendingRefresh = false;
let tiboPendingForce = false;
let sidebarUpdateStatus: UpdateStatusPayload | null = null;
let sidebarUpdateCheckedOnce = false;
let sidebarUpdateApplying = false;
let sidebarDismissedUpdateKey = "";
let prefsData: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let draftPrefs: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let modelList: ModelListPayload["models"] = [];
let sidebarDomainProfiles: DomainProfilePayload[] = [];
let sbInspectedProfileId = "software_engineering";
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

let activeDrawer: "accounts" | "agy" | "quota" | "model" | null =
  hotState?.activeDrawer && hotState.activeDrawer !== ("agents" as never) ? hotState.activeDrawer : null;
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
let hasActiveExecution = false;
let stickyLiveCallId: string | null = null;
let selectedTurnCallId: string | null = null;
let pinnedTurnRecord: TelemetryRecord | null = null;
let expandedResultCallId = "";
let currentSummaryText = "";
const expandedPlanCallIds = new Set<string>();
const expandedStepsCallIds = new Set<string>();
let telemetryPollTimer: number | null = null;
let lastTelemetryRevision: string | null = null;
let sbWindowFocused = typeof document.hasFocus === "function" ? document.hasFocus() : true;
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
let lastAppliedInvocationMs = 0;
let pendingInvocationWhileSaving: SidebarInvocationEvent | null = null;
let viewSyncInitialized = false;
let lastSeenViewKey: string | null = null;
let lastSeenViewMtimeUs = 0;
let pendingViewWhileSaving: SidebarViewEvent | null = null;
let draftSessionKey: string | null = hostBoundSessionKey;
let suppressTempReplayForKey: string | null = null;
let currentSessionTitle: string | null = null;
let recentSessions: SidebarSessionItem[] = [];
let bindingGeneration = 0;
const pendingToolInputGensByKey = new Map<string, number>();
const pendingTempAdoptionByKey = new Map<string, string>();
const pendingTempAdoptTargetByTempKey = new Map<string, { permanentKey: string; gen: number }>();
let pendingAnonToolInputGen: number | null = null;
let viewPersistInFlight = false;
let viewPersistQueuedMode: TelemetryViewMode | null = null;
let pendingConfigSync: PendingConfigSyncState = hotState?.pendingConfigSync ?? null;
let autoEnableOnOpenAttempted = Boolean(hotState?.reloaded);
let userManuallyToggledCodex = false;
let autoCreatedTempKey: string | null =
  hotState?.autoCreatedTempKey ?? (hostBoundSessionKey?.startsWith("conv-auto-") ? hostBoundSessionKey : null);
let bootAutoEnablePending = !hotState?.reloaded;
let prefsLastFetchFailed = false;
let profileCreatorDraft: ProfileCreatorDraftState = hotState?.profileCreatorDraft ?? null;
let agentCreatorDraft: AgentCreatorDraftState = hotState?.agentCreatorDraft ?? null;
let sbAccOpen = { model: false, exhausted: false, profiles: false, rules: false, pi: false };
let sbGlobalRulesData: GlobalRulesPayload | null = hotState?.globalRulesData ?? null;
let sbGlobalRulesLoading = false;
let sbGlobalRulesBusy = false;
let sbGlobalRulesError: string | null = null;
let sbGlobalRulesReqSeq = 0;
let sbPiAgentData: PiAgentStatusPayload | null = hotState?.piAgentData ?? null;
let sbPiAgentLoading = false;
let sbPiAgentBusy = false;
let sbPiAgentError: string | null = null;
let sbPiAgentReqSeq = 0;
let sbCodexInstallBusy = false;
let sbCodexInstallError: string | null = null;
let sbCodexInstallReqSeq = 0;
let sbEnginesData: EngineSummaryPayload[] = Array.isArray(sbPiAgentData?.engines) ? sbPiAgentData.engines : [];
let sbEnginesRevision: number | null = typeof sbPiAgentData?.engines_revision === "number" ? sbPiAgentData.engines_revision : null;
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
  hasActiveExecution = false;
  stickyLiveCallId = null;
  selectedTurnCallId = null;
  pinnedTurnRecord = null;
  expandedResultCallId = "";
  currentSummaryText = "";
}

function bumpBindingGeneration(clearDisplay = true): number {
  bindingGeneration += 1;
  telemetryReqSeq += 1;
  telemetryInFlightKey = null;
  lastTelemetryRevision = null;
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
  const baseEngine = normalizeExecutionEngine(prefsData.execution_engine);
  const bindings = normalizeStageBindings(prefsData.stage_bindings);
  const allCodexPool = (["plan", "execute", "review"] as const).every(
    (stage) => !isIndependentEngine(bindings[stage]?.engine_id || baseEngine, sbEnginesData),
  );
  if (!allCodexPool) {
    return false;
  }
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

function generateSessionKey(prefix = "conv-"): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`;
  }
  return `${prefix}${Date.now().toString(36)}-${Math.random().toString(16).slice(2, 8)}`;
}

function ensureSessionKeyForWrite(opts: { syntheticAuto?: boolean } = {}): string {
  if (hostBoundSessionKey) return hostBoundSessionKey;
  if (currentSessionKey && currentSessionKey.startsWith("conv-")) {
    hostBoundSessionKey = currentSessionKey;
    return hostBoundSessionKey;
  }
  const fresh = generateSessionKey(opts.syntheticAuto ? "conv-auto-" : "conv-");
  hostBoundSessionKey = fresh;
  currentSessionKey = fresh;
  draftSessionKey = fresh;
  if (profileCreatorDraft && profileCreatorDraft.sessionKey === null) {
    profileCreatorDraft = { sessionKey: fresh };
  }
  if (agentCreatorDraft && agentCreatorDraft.sessionKey === null) {
    agentCreatorDraft = { sessionKey: fresh };
  }
  return fresh;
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
  const isIndependent = !isAnyStageCodexPool(p, sbEnginesData);
  const guardLine =
    !isIndependent && p.codex_enabled !== false && guard?.paused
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
  const decisionLines = quotaDecisionsCtrl.getContextLines(key, { excludeCodex: isIndependent });
  return formatSessionContextText({
    key,
    prefs: p,
    domainProfiles: sidebarDomainProfiles,
    engines: sbEnginesData,
    includeDisableAck: opts.includeDisableAck,
    agyExhausted,
    guardLine,
    agyLine,
    decisionLines,
    openStatusToolName: MCP_TOOLS.OPEN_STATUS,
  });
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
        const nextIsIndependent = !isAnyStageCodexPool(nextPrefs, sbEnginesData);
        const hasCodexGuardPaused = Boolean(
          nextPrefs.codex_enabled &&
            !nextIsIndependent &&
            quotaData?.quota_guard?.paused,
        );
        const hasQuotaDecisions = Boolean(
          key && quotaDecisionsCtrl.getContextLines(key, { excludeCodex: nextIsIndependent }).length > 0,
        );
        const decision = decideModelContextAction({
          hostBoundSessionKey: key,
          prefs: nextPrefs,
          pendingConfigSync,
          hasAgyAlert: Boolean(agyAlert),
          hasCodexGuardPaused,
          hasQuotaDecisions,
          codexQuotaUnavailable: isSidebarCodexQuotaUnavailable(),
        });

        if (
          decision.kind === "skip_stale" &&
          !isProfileCreatorDraftActive(profileCreatorDraft, key) &&
          !isAgentCreatorDraftActive(agentCreatorDraft, key)
        ) {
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
        const systemBlock =
          decision.kind === "attach"
            ? (() => {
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
                return text ? { reason: decision.reason, label, text } : null;
              })()
            : null;
        const composed = composeModelContextBlocks({
          systemDecision: decision,
          systemBlock,
          profileCreatorDraft,
          currentSessionKey: key,
          profileCreatorBlock: {
            label: PROFILE_CREATOR_SLASH_COMMAND,
            text: t("profContextPrompt"),
          },
          agentCreatorDraft,
          agentCreatorBlock: {
            label: AGENT_CREATOR_SLASH_COMMAND,
            text: t("agentContextPrompt"),
          },
        });
        if (composed.kind === "skip_stale") {
          continue;
        }
        if (!caps?.updateModelContext) {
          if (composed.blocks.length > 0 || (lastSyncedContextSig !== "" && lastSyncedContextSig !== "empty")) {
            ok = false;
          }
          continue;
        }
        if (composed.sig !== lastSyncedContextSig) {
          await app.updateModelContext({
            content: composed.blocks as any,
          });
          lastSyncedContextSig = composed.sig;
          lastSyncedContextKey = composed.key;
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
  return normalizeSharedUserPrefs(raw, DEFAULT_PREFS, prefsData?.routing_policy);
}

function shortModelName(modelId?: string | null): string {
  const raw = (modelId || DEFAULT_CODEX_FALLBACK_MODEL).trim();
  return raw.replace(/^gpt-/i, "");
}

const phaseColor = resolvePhaseColor;
const phaseBadgeLabel = resolvePhaseBadgeLabel;
const phaseTitle = resolvePhaseTitle;

function miniRingSvg(remPct: number, tone: string): string {
  return renderMiniRingSvg(remPct, tone, 14);
}

function quotaTone(usedPct: number): { color: string; cls: string; pillCls: string } {
  const rem = 100 - usedPct;
  const meta = resolveQuotaTone(rem);
  return {
    color: meta.color,
    cls: meta.barCls,
    pillCls: meta.level === "err" ? "is-err" : meta.level === "warn" ? "is-warn" : "",
  };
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
    opts.push({
      id: m.id,
      label: m.id,
      efforts: m.supported_reasoning_efforts?.length ? m.supported_reasoning_efforts : DEFAULT_EFFORTS,
    });
  }
  for (const fallback of [
    prefsData.auto_primary_model,
    prefsData.auto_review_model,
    prefsData.manual_model,
    DEFAULT_CODEX_FALLBACK_MODEL,
    "gpt-6.2-sol",
    "gpt-6.2-astra",
  ]) {
    if (fallback && !seen.has(fallback)) {
      seen.add(fallback);
      opts.push({ id: fallback, label: fallback, efforts: DEFAULT_EFFORTS });
    }
  }
  return opts;
}

function getSupportedEfforts(modelId?: string | null): string[] {
  const found = modelList.find((m) => m.id === modelId);
  return found?.supported_reasoning_efforts?.length ? found.supported_reasoning_efforts : DEFAULT_EFFORTS;
}

function hasUnsavedModelChanges(): boolean {
  return false;
}

function hasUnsavedQuotaChanges(): boolean {
  if (!prefsLoaded) return false;
  return JSON.stringify(draftPrefs.reset_credit_policy) !== JSON.stringify(prefsData.reset_credit_policy);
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
  const viewPrefs = activeDrawer === "model" ? draftPrefs : prefsData;
  const hasPolicyOverride = Boolean(prefsData.has_policy_override);
  const quotaUnavailable = isSidebarCodexQuotaUnavailable();
  const quotaUnavailableChip = quotaUnavailable
    ? `<span class="sb-chip sb-chip-switch is-warn"><span class="sb-chip-dot"></span>${escapeHtml(t("sbStatusSwitchQuotaUnavailable"))}</span>`
    : "";
  const customScopeChip = hasPolicyOverride
    ? `<span class="sb-chip sb-chip-scope is-custom">${escapeHtml(t("sbSessionScopeCustom"))}</span>`
    : `<span class="sb-chip sb-chip-scope is-global">${escapeHtml(t("sbSessionScopeGlobalShort"))}</span>`;

  const askChip =
    viewPrefs.quota_exhausted_behavior === "ask_user"
      ? `<span class="sb-chip sb-chip-secondary is-exhausted-ask">${escapeHtml(t("sbExhaustedAskChip"))}</span>`
      : viewPrefs.quota_exhausted_behavior === "wait_for_reset"
        ? `<span class="sb-chip sb-chip-secondary is-exhausted-wait">${escapeHtml(t("sbExhaustedWaitChip"))}</span>`
        : "";

  const curEngine = normalizeExecutionEngine(viewPrefs.execution_engine);
  const enginePillChip =
    curEngine === "pi"
      ? `<span class="sb-chip is-mode-auto">${escapeHtml(t("sbChipEnginePi"))}</span>`
      : curEngine !== "codex"
        ? `<span class="sb-chip is-on">${escapeHtml(engineShortBadgeLabel(curEngine, sbEnginesData))}</span>`
        : "";
  const curIntensity = normalizeCollaborationIntensity(viewPrefs.collaboration_intensity);
  const curProf = normalizeDefaultProfile(viewPrefs.default_profile);
  const curAutonomy = normalizeAutonomyLevel(viewPrefs.default_autonomy);
  const curElastic = normalizeQuotaElasticity(viewPrefs.quota_elasticity);
  const intensityLabel =
    curIntensity === "strict"
      ? t("sbIntensityStrict")
      : curIntensity === "light"
        ? t("sbIntensityLight")
        : t("sbIntensityStandard");
  const stratToneCls =
    curIntensity === "strict" ? "is-mode-auto" : curIntensity === "light" ? "is-strat-balanced" : "is-strat-codex";
  const profileLabel =
    curProf !== "auto"
      ? profileShortLabel(curProf, sidebarDomainProfiles.find((p) => p.id === curProf))
      : "";
  const profileChip = profileLabel
    ? `<span class="sb-chip is-mode-auto">${escapeHtml(profileLabel)}</span>`
    : "";
  const autonomyLabel =
    curAutonomy === "autopilot"
      ? t("sbAutonomyAutopilot")
      : curAutonomy === "copilot"
        ? t("sbAutonomyCopilot")
        : t("sbAutonomyCheckpoint");
  const autonomyToneCls =
    curAutonomy === "autopilot" ? "is-mode-auto" : curAutonomy === "copilot" ? "is-mode-manual" : "is-custom";
  const elasticModeLabel =
    curElastic.mode === "conservative"
      ? t("sbElasticityConservative")
      : curElastic.mode === "aggressive"
        ? t("sbElasticityAggressive")
        : t("sbElasticityBalanced");
  const elasticChip = curElastic.enabled
    ? `<span class="sb-chip sb-chip-elastic ${curElastic.mode === "conservative" ? "is-on" : curElastic.mode === "aggressive" ? "is-mode-auto" : "is-mode-manual"}">${escapeHtml(t("sbChipElasticPrefix", { mode: elasticModeLabel }))}</span>`
    : "";
  const activeWaves = snapshot?.active_waves || [];
  const waveChip = activeWaves.length
    ? `<span class="sb-chip is-strat-codex">Wave ${activeWaves[0].aggregated.completed_count}/${activeWaves[0].aggregated.total_count}</span>`
    : "";
  const detailChips = quotaUnavailable
    ? askChip
    : `
      ${enginePillChip}
      ${profileChip}
      <span class="sb-chip sb-chip-strat ${stratToneCls}">${escapeHtml(intensityLabel)}</span>
      <span class="sb-chip sb-chip-autonomy ${autonomyToneCls}">${escapeHtml(autonomyLabel)}</span>
      ${elasticChip}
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

function getEffectiveCodexBinding(): {
  mode: "pinned" | "follow_global";
  pinnedAccountId: string | null;
  effectiveAccountId: string | null;
  status: string;
  unavailable: boolean;
} {
  const fromPrefs =
    typeof prefsData.codex_account_id === "string" && prefsData.codex_account_id.trim()
      ? prefsData.codex_account_id.trim()
      : null;
  const serverBinding = accountPoolData?.account_binding;
  const pinnedId = fromPrefs || (serverBinding?.mode === "pinned" ? serverBinding.pinned_account_id || null : null);
  if (!pinnedId) {
    const globalId =
      (typeof accountPoolData?.active_account_id === "string" && accountPoolData.active_account_id.trim()) ||
      committedCodexAccountId ||
      null;
    return {
      mode: "follow_global",
      pinnedAccountId: null,
      effectiveAccountId: globalId,
      status: serverBinding?.status || "ready",
      unavailable: false,
    };
  }
  const poolAcc = accountPoolData?.accounts?.find((a) => a.id === pinnedId) || null;
  let status = serverBinding?.mode === "pinned" && serverBinding.pinned_account_id === pinnedId ? serverBinding.status : "ready";
  if (accountPoolData?.accounts?.length) {
    if (!poolAcc) status = "missing";
    else if (!poolAcc.enabled) status = "disabled";
    else if (!poolAcc.has_auth) status = "no_auth";
    else status = "ready";
  }
  return {
    mode: "pinned",
    pinnedAccountId: pinnedId,
    effectiveAccountId: status === "missing" ? null : pinnedId,
    status,
    unavailable: status !== "ready",
  };
}

function getMatchedLiveCodexQuota(): QuotaPayload | null {
  const liveQ = quotaData?.available ? quotaData : null;
  if (!liveQ) return null;
  const binding = getEffectiveCodexBinding();
  if (binding.mode === "pinned" && binding.unavailable) return null;
  const targetId = binding.effectiveAccountId;
  if (!targetId) return liveQ;
  const liveQuotaAccId =
    typeof liveQ.account_id === "string" && liveQ.account_id.trim()
      ? liveQ.account_id.trim()
      : null;
  return liveQuotaAccId && liveQuotaAccId === targetId ? liveQ : null;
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
  const binding = getEffectiveCodexBinding();
  const isPinned = binding.mode === "pinned";
  const effectiveAcc =
    (binding.effectiveAccountId ? accountPoolData?.accounts?.find((a) => a.id === binding.effectiveAccountId) : null) ||
    (!isPinned ? accountPoolData?.accounts?.find((a) => a.is_active) || accountPoolData?.accounts?.[0] || null : null);
  const label = isPinned && binding.unavailable
    ? binding.pinnedAccountId || "Codex"
    : (effectiveAcc?.id === "default" && effectiveAcc?.email) ||
      effectiveAcc?.email ||
      effectiveAcc?.label ||
      (isPinned ? binding.pinnedAccountId : accountPoolData?.active_account_label) ||
      "Default (~/.codex)";
  const matchedLiveQ = getMatchedLiveCodexQuota();
  const plan = isPinned && binding.unavailable ? null : matchedLiveQ?.plan_type || effectiveAcc?.plan_type || null;
  const p5h = isPinned && binding.unavailable ? null : matchedLiveQ?.primary ? matchedLiveQ.primary.remaining_percent : (effectiveAcc?.primary_remaining_percent ?? null);
  const p7d = isPinned && binding.unavailable ? null : matchedLiveQ?.secondary ? matchedLiveQ.secondary.remaining_percent : (effectiveAcc?.secondary_remaining_percent ?? null);
  const fetchedAt = isPinned && binding.unavailable ? null : matchedLiveQ?.fetched_at ?? effectiveAcc?.last_checked_at ?? null;
  const p5hReset = isPinned && binding.unavailable ? null : matchedLiveQ?.primary?.resets_at ?? effectiveAcc?.resets_at ?? null;
  const p7dReset = isPinned && binding.unavailable ? null : matchedLiveQ?.secondary?.resets_at ?? effectiveAcc?.secondary_resets_at ?? null;
  const autoOn = prefsData.account_rotation_enabled !== false;
  const autoStatus = accountPoolData?.auto_switch?.status;
  const autoBadge = isPinned
    ? { label: t("accSessionPinnedChip"), cls: "is-info" }
    : autoOn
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
  if (isPinned && binding.unavailable) {
    codexAlertTone = "err";
    extraParts.push(`<span class="sb-chip is-err">${escapeHtml(t("accSessionUnavailableChip"))}</span>`);
  } else if (guardPausedFresh) {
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

function renderSidebarUpdateBanner(): void {
  const host = document.getElementById("sb-update-alert-host");
  if (!host) return;
  const dismissedKey = sidebarDismissedUpdateKey || prefsData.dismissed_update_version || "";
  if (!shouldShowUpdateReminder(sidebarUpdateStatus, dismissedKey) || !sidebarUpdateStatus) {
    setElementHtmlIfChanged(host, "");
    return;
  }
  const st = sidebarUpdateStatus;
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
  const actionBtn = st.can_fast_forward
    ? `<button type="button" class="btn btn-update-brand" id="sb-update-apply" ${sidebarUpdateApplying ? "disabled" : ""}>${ICONS.download}<span>${escapeHtml(sidebarUpdateApplying ? t("updUpdating") : t("updApplyBtn"))}</span></button>`
    : `<button type="button" class="btn btn-update-brand" id="sb-update-release" data-open-url="${escapeHtml(safeHref)}">${ICONS.externalLink}<span>${escapeHtml(t("updReleaseLink"))}</span></button>`;
  setElementHtmlIfChanged(
    host,
    `<div class="sb-update-alert" role="status">
      <div class="sb-update-head">
        <span class="sb-update-title"><span class="sb-update-dot" aria-hidden="true"></span><span>${escapeHtml(title)}</span></span>
        <button type="button" class="sb-update-close" id="sb-update-dismiss" title="${escapeHtml(t("updBannerDismissTitle"))}" aria-label="${escapeHtml(t("updBannerDismissTitle"))}">×</button>
      </div>
      <div class="sb-update-meta mono tabular">${escapeHtml(meta)}</div>
      <div class="sb-update-actions">${actionBtn}</div>
    </div>`,
  );
}

async function checkSidebarPluginUpdate(): Promise<void> {
  if (
    lifecycleAbort.signal.aborted ||
    sidebarUpdateCheckedOnce ||
    !prefsLoaded ||
    prefsLoadFailed ||
    prefsLastFetchFailed ||
    prefsData.auto_check_update === false
  ) {
    return;
  }
  sidebarUpdateCheckedOnce = true;
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_CHECK_UPDATE,
      arguments: { fetch: true, force: false },
    });
    if (lifecycleAbort.signal.aborted) return;
    const data = extractStructuredPayload<UpdateStatusPayload>(res);
    if (data && !res?.isError) {
      sidebarUpdateStatus = data;
      renderSidebarUpdateBanner();
    }
  } catch {
    // Non-fatal background update check.
  }
}

async function applySidebarPluginUpdate(): Promise<void> {
  if (sidebarUpdateApplying) return;
  sidebarUpdateApplying = true;
  renderSidebarUpdateBanner();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_APPLY_UPDATE,
      arguments: {},
    });
    const data = extractStructuredPayload<UpdateStatusPayload>(res);
    if (data) {
      sidebarUpdateStatus = data;
      if (data.ok && data.updated) {
        showToast(
          data.restart_required
            ? t("updSuccessRestart", { prev: data.previous_commit || "-", curr: data.local_commit || "-" })
            : t("updSuccessUiOnly", { prev: data.previous_commit || "-", curr: data.local_commit || "-" }),
        );
      } else if (!data.ok && data.error) {
        showToast(t("updFailed", { err: data.error.slice(0, 60) }), true);
      }
    }
  } catch (err) {
    showToast(t("updFailed", { err: String(err).slice(0, 60) }), true);
  } finally {
    sidebarUpdateApplying = false;
    renderSidebarUpdateBanner();
  }
}

function renderHeaderPills(): void {
  renderTopCodexToggle();
  renderAgyTopBar();
  renderAccountTopBar();
  renderEffectiveStatusBar();
  renderSidebarUpdateBanner();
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
  if (!tiboData?.enabled) {
    setElementHtmlIfChanged(host, "");
    return;
  }
  const cards: string[] = [];
  const plan = tiboData.active_plan;
  const unconfirmed = tiboData.unconfirmed_plan;
  const tease = tiboData.tease_signal;
  const hasActivePlan = Boolean(plan && plan.scheduled_at && plan.scheduled_at > Date.now() / 1000);
  if (hasActivePlan && plan) {
    if (!plan.dismissed && plan.scheduled_at) {
      const dtStr = formatShortDateTime(plan.scheduled_at);
      const eta = formatCountdownShort(plan.scheduled_at);
      const timeLine =
        plan.time_precision === "approximate"
          ? t("tiboAlertTimeApprox", { time: dtStr, eta })
          : t("tiboAlertTimeExact", { time: dtStr, eta });
      const age = formatRelativeAge(plan.published_at);
      const safePlanUrl = sanitizeTiboExternalUrl(plan.url) || "https://x.com/thsottiaux";
      cards.push(`<div class="sb-tibo-alert" role="status">
      <div class="sb-tibo-head">
        <span class="sb-tibo-tag">${ICONS.bell}<span>${escapeHtml(t("tiboAlertTag"))}</span></span>
        ${age ? `<span class="sb-tibo-age mono tabular">${escapeHtml(age)}</span>` : ""}
      </div>
      <div class="sb-tibo-time mono tabular">${escapeHtml(timeLine)}</div>
      <div class="sb-tibo-hint">${escapeHtml(t("tiboAlertConsumeHint"))}</div>
      <div class="sb-tibo-text">${escapeHtml(formatTiboMatchExcerpt(plan.text, plan.evidence))}</div>
      <div class="sb-tibo-actions">
        <button type="button" class="btn btn-primary" data-open-url="${escapeHtml(safePlanUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboOpenPost"))}</span></button>
        <button type="button" class="btn btn-subtle" data-tibo-dismiss="${escapeHtml(plan.id)}">${escapeHtml(t("tiboDismiss"))}</button>
      </div>
    </div>`);
    }
  } else if (unconfirmed) {
    if (!unconfirmed.dismissed) {
      const age = formatRelativeAge(unconfirmed.published_at);
      const excerpt = formatTiboMatchExcerpt(unconfirmed.text, unconfirmed.evidence);
      const safeUnconfirmedUrl = sanitizeTiboExternalUrl(unconfirmed.url) || "https://x.com/thsottiaux";
      cards.push(`<div class="sb-tibo-alert is-signal" role="status">
      <div class="sb-tibo-head">
        <span class="sb-tibo-tag">${ICONS.bell}<span>${escapeHtml(t("tiboUnconfirmedAlertTag"))}</span></span>
        ${age ? `<span class="sb-tibo-age mono tabular">${escapeHtml(age)}</span>` : ""}
      </div>
      <div class="sb-tibo-hint">${escapeHtml(t("tiboUnconfirmedHint"))}</div>
      ${excerpt ? `<div class="sb-tibo-text">${escapeHtml(excerpt)}</div>` : ""}
      <div class="sb-tibo-actions">
        <button type="button" class="btn btn-subtle" data-open-url="${escapeHtml(safeUnconfirmedUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboOpenPost"))}</span></button>
        <button type="button" class="btn btn-subtle" data-tibo-dismiss="${escapeHtml(unconfirmed.id)}">${escapeHtml(t("tiboDismiss"))}</button>
      </div>
    </div>`);
    }
  } else if (tease && !tease.dismissed) {
    const age = formatRelativeAge(tease.published_at);
    const excerpt = formatTiboMatchExcerpt(tease.text, tease.matched_keywords || tease.evidence);
    const adv = tiboData.reset_advisory;
    const corroborating = adv?.level === "high" ? adv.latest_incident : null;
    const safeTeaseUrl = sanitizeTiboExternalUrl(tease.url) || "https://x.com/thsottiaux";
    const safeIncidentUrl = sanitizeTiboExternalUrl(corroborating?.url);
    cards.push(`<div class="sb-tibo-alert is-signal" role="status">
      <div class="sb-tibo-head">
        <span class="sb-tibo-tag">${ICONS.bell}<span>${escapeHtml(t("tiboTeasedAlertTag"))}</span></span>
        ${age ? `<span class="sb-tibo-age mono tabular">${escapeHtml(age)}</span>` : ""}
      </div>
      <div class="sb-tibo-hint">${escapeHtml(t("tiboTeasedHint"))}</div>
      ${
        corroborating
          ? `<div class="sb-tibo-hint">${escapeHtml(t("tiboAdvisoryCorroboration", { name: corroborating.name }))}</div>`
          : ""
      }
      ${excerpt ? `<div class="sb-tibo-text">${escapeHtml(excerpt)}</div>` : ""}
      <div class="sb-tibo-actions">
        <button type="button" class="btn btn-subtle" data-open-url="${escapeHtml(safeTeaseUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboOpenPost"))}</span></button>
        ${
          safeIncidentUrl
            ? `<button type="button" class="btn btn-subtle" data-open-url="${escapeHtml(safeIncidentUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboAdvisoryIncidentLink"))}</span></button>`
            : ""
        }
        <button type="button" class="btn btn-subtle" data-tibo-dismiss="${escapeHtml(tease.id)}">${escapeHtml(t("tiboDismiss"))}</button>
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
    const binding = getEffectiveCodexBinding();
    host.innerHTML = `<div class="sb-drawer">
      <div class="sb-drawer-fixed">${renderCodexSubTabs("accounts")}</div>
      <div class="sb-drawer-scroll" data-drawer-scroll="accounts">
        ${renderAccountPoolPanel(accountPoolData, prefsData.account_rotation_enabled !== false, accountBusy, "sb", {
          activeQuota: quotaData,
          proactiveEarliestReset:
            prefsData.account_rotation_enabled !== false && Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5) > 0,
          bufferPct: Number(prefsData.quota_guard_5h_min_remaining_percent ?? 5),
          autoDetailsOpen: codexAutoDetailsOpen,
          warmupDetailsOpen: codexWarmupDetailsOpen,
          warmupDraft: warmupDraft || normalizeWarmupDraft(accountPoolData?.warmup?.config || prefsData.daily_warmup),
          warmupSaving,
          warmupRunning,
          error: accountPoolError,
          loading: accountPoolLoading,
          sessionBinding: {
            sessionKey: currentSessionKey,
            mode: binding.mode,
            pinnedAccountId: binding.pinnedAccountId,
            effectiveAccountId: binding.effectiveAccountId,
            status: binding.status,
            canBind: Boolean(currentSessionKey),
          },
        })}
      </div>
    </div>`;
    restoreScroll("accounts");
    return;
  }

  if (activeDrawer === "quota") {
    const binding = getEffectiveCodexBinding();
    const expectedAccId =
      binding.mode === "pinned"
        ? binding.effectiveAccountId || binding.pinnedAccountId || null
        : binding.effectiveAccountId || currentActiveCodexAccountId();
    const q =
      binding.mode === "pinned" &&
      expectedAccId &&
      quotaData?.account_id &&
      quotaData.account_id !== expectedAccId
        ? null
        : quotaData;
    const targetAccId = expectedAccId || q?.account_id || currentActiveCodexAccountId();
    pendingRedeemKey = loadPendingRedeemKey(targetAccId);
    if (confirmResetOpen && confirmRedeemAccountId && targetAccId && confirmRedeemAccountId !== targetAccId) {
      confirmResetOpen = false;
      confirmRedeemAccountId = null;
    }
    const activeAcc =
      (targetAccId ? accountPoolData?.accounts?.find((a) => a.id === targetAccId) : null) ||
      (binding.mode !== "pinned" ? accountPoolData?.accounts?.find((a) => a.is_active) : null) ||
      null;
    const activeAccountLabel =
      (activeAcc?.id === "default" && activeAcc?.email) ||
      activeAcc?.email ||
      activeAcc?.label ||
      (binding.mode === "pinned" ? binding.pinnedAccountId : accountPoolData?.active_account_label) ||
      targetAccId ||
      "";
    const credits = q?.reset_credits_available ?? 0;
    const pol = draftPrefs.reset_credit_policy;
    let bodyHtml = "";

    if (q?.mode === "api_key") {
      bodyHtml = `<div class="sb-desc">${escapeHtml(t("quotaApiKey"))}</div>`;
    } else if (!q?.available) {
      bodyHtml = `<div class="sb-desc">${escapeHtml(t("quotaUnavailable"))}</div>`;
    } else {
      const planBadge = q.plan_type ? `<span class="sb-chip is-custom">${escapeHtml(String(q.plan_type).toUpperCase())}</span>` : "";
      const availCards = (q.reset_credits || []).filter((c) => c.status === "available" || c.status === "unknown");
      const creditExpiry = formatResetCreditExpiry(availCards);
      const creditExpiryChip = creditExpiry
        ? `<span class="sb-chip ${creditExpiry.sbTone} mono tabular" title="${escapeHtml(creditExpiry.fullTitle)}">${escapeHtml(creditExpiry.label)}</span>`
        : "";
      const cardSelectHtml = availCards.length >= 2
        ? `<div class="sb-field">
            <label for="sb-credit-select">${escapeHtml(t("sbCreditSelectCard"))}</label>
            <select id="sb-credit-select" class="sb-select" data-credit-account="${escapeHtml(q.account_id || "")}">
              <option value="" ${!selectedCreditId ? "selected" : ""}>${escapeHtml(t("sbCreditAutoSelect"))}</option>
              ${availCards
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
            }`
          : t("tiboNoAlert");
      bodyHtml = `
        <div class="sb-credit-row">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${planBadge}
            <span class="sb-chip ${credits > 0 ? "is-warn" : "is-mode-manual"} mono tabular">${escapeHtml(t("quotaCredits", { n: credits }))}</span>
            ${creditExpiryChip}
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
                <span>${escapeHtml(t("sbUseResetConfirm", { label: activeAccountLabel || targetAccId || "Codex" }))}</span>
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
              ${tiboOn ? `${renderTiboSaysBadge(tiboData)}${renderTiboLastResetBadge(tiboData)}` : `<span class="agy-pill">${escapeHtml(t("codexWarmupOff"))}</span>`}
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

  // Model & orchestration drawer (selection-only Day-1 cockpit; Agents management lives in Dashboard)
  const opts = getModelOptions();
  const isCustomSession = Boolean(prefsData.has_session_override);
  const savedEnabled = prefsData.codex_enabled === true;
  const modelDirty = hasUnsavedModelChanges();
  const pendingCount = 0;

  const cockpitHtml = renderOrchestrationCockpit({
    scope: "sidebar",
    prefs: draftPrefs,
    savedPrefs: prefsData,
    quota: quotaData,
    modelOptions: opts,
    getSupportedEfforts,
    domainProfiles: sidebarDomainProfiles,
    inspectedProfileId: sbInspectedProfileId,
    profileCreatorAttached: isProfileCreatorDraftActive(profileCreatorDraft, hostBoundSessionKey),
    agentCreatorAttached: isAgentCreatorDraftActive(agentCreatorDraft, hostBoundSessionKey),
    snapshot,
    accordions: sbAccOpen,
    globalRules: sbGlobalRulesData,
    globalRulesLoading: sbGlobalRulesLoading,
    globalRulesBusy: sbGlobalRulesBusy,
    globalRulesError: sbGlobalRulesError,
    piAgent: sbPiAgentData,
    piAgentLoading: sbPiAgentLoading,
    piAgentBusy: sbPiAgentBusy,
    piAgentError: sbPiAgentError,
    codexInstallBusy: sbCodexInstallBusy,
    codexInstallError: sbCodexInstallError,
    engines: sbEnginesData,
  });

  const stickySaveHtml = modelDirty
    ? `<div class="fg-sticky-bar" role="region" aria-label="${escapeHtml(t("orchUnsavedBadge"))}">
        <span class="fg-sticky-label"><span class="dot dot-pulse"></span>${escapeHtml(t("intelStickyUnsaved", { n: pendingCount }))}</span>
        <div class="fg-sticky-actions">
          <button type="button" class="btn btn-subtle" id="sb-discard-model-prefs" ${Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("orchDiscardBtn"))}</button>
          <button type="button" class="btn btn-primary" id="sb-save-model-prefs" ${Boolean(inFlightSessionSave) || prefsLoading || Boolean(hostBoundSessionKey && draftSessionKey !== hostBoundSessionKey) ? "disabled" : ""}>${escapeHtml(t("sbSaveSessionPolicy"))}</button>
        </div>
      </div>`
    : "";

  host.innerHTML = `<div class="sb-drawer">
    <div class="sb-drawer-fixed">
      <div class="sb-drawer-head">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="sb-drawer-title">${escapeHtml(t("sbModelDrawerTitle"))}</span>
        </div>
        <div class="sb-drawer-actions">
          ${isCustomSession || contextClearPending ? `<button type="button" class="btn btn-subtle" id="sb-reset-session-prefs" ${Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("sbResetSessionPrefs"))}</button>` : ""}
        </div>
      </div>
    </div>
    <div class="sb-drawer-scroll" data-drawer-scroll="model">
      ${!savedEnabled ? `<div class="cockpit-micro-desc" style="color:var(--fg-warn);">${escapeHtml(t("sbCodexOffDrawerHint"))}</div>` : ""}
      ${cockpitHtml}
      ${stickySaveHtml}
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
          ${ICONS.codexMark}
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
        <div id="sb-update-alert-host"></div>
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
          <div class="sb-hero signal-row" id="sb-hero">
            ${sessionWave}
            <div class="signal-main">
              <div class="sb-orb"><canvas id="sb-orb-canvas" aria-hidden="true"></canvas></div>
              <div class="signal-body">
                <div class="sb-title-row">
                  <span class="sb-title signal-title" id="sb-title" role="status">${escapeHtml(t("orbIdle"))}</span>
                  <span class="sb-meta mono tabular" id="sb-meta"></span>
                </div>
                <div class="signal-model-row" id="sb-hero-model" hidden>
                  <span class="signal-model-name" id="sb-hero-model-name"></span>
                  <span class="signal-effort-pill" id="sb-hero-effort" hidden></span>
                </div>
              </div>
            </div>
          </div>
          <div class="sb-turn-strip" id="sb-turn-strip" hidden></div>
          <div class="sb-prompt-quote" id="sb-prompt">${escapeHtml(t("orbIdleSub"))}</div>
          <div id="sb-err"></div>
          <div id="sb-progress"></div>
          <div id="sb-steps"></div>
          <div id="sb-summary"></div>
          <div id="sb-files"></div>
          <div class="sb-foot tabular" id="sb-foot"></div>
        </div>
      </div>
    </section>`;

  const canvas = document.getElementById("sb-orb-canvas") as HTMLCanvasElement | null;
  if (canvas) {
    try {
      orb = new ParticleOrb(canvas, 32, 26);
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

function renderStatusBanner(_isRunning: boolean): void {
  // Keep execution panel focused on live status, plan, and steps without rotating promo tips.
  const bannerHost = document.getElementById("sb-view-banner-host");
  if (bannerHost && bannerHost.innerHTML) {
    bannerHost.innerHTML = "";
  }
  lastBannerSig = "clean";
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

interface ScopedTurnItem extends TelemetryRecord {
  _isRunning: boolean;
}

interface ScopedTurnBundle {
  turns: ScopedTurnItem[];
  totalDurationMs: number;
  totalTokens: number;
  hasMixedEngines: boolean;
  hasActiveTurn: boolean;
  latestCallId: string;
  allChangedFiles: ChangedFile[];
}

function shortTurnEngineTag(rec: TelemetryRecord): string {
  return engineShortBadgeLabel(rec.engine, sbEnginesData) || "Codex";
}

function collectScopedTurns(
  anchor: TelemetryRecord | null,
  activeCalls: TelemetryRecord[],
  historyCalls: TelemetryRecord[],
): ScopedTurnBundle {
  const seen = new Set<string>();
  const completedDesc: ScopedTurnItem[] = [];
  const runningAsc: ScopedTurnItem[] = [];

  const matchesScope = (r: TelemetryRecord): boolean => {
    if (telemetryViewMode === "session") {
      return Boolean(currentSessionKey && r.session_key === currentSessionKey);
    }
    if (!anchor) return false;
    if (anchor.session_key && r.session_key) return r.session_key === anchor.session_key;
    if (anchor.thread_id && r.thread_id) return r.thread_id === anchor.thread_id;
    return r.call_id === anchor.call_id;
  };

  for (const r of activeCalls) {
    if (!r.call_id || seen.has(r.call_id) || !matchesScope(r)) continue;
    seen.add(r.call_id);
    runningAsc.push({ ...r, _isRunning: true });
  }
  for (const r of historyCalls) {
    if (!r.call_id || seen.has(r.call_id) || !matchesScope(r)) continue;
    seen.add(r.call_id);
    completedDesc.push({ ...r, _isRunning: false });
  }
  runningAsc.sort((a, b) => (b.elapsed_ms || 0) - (a.elapsed_ms || 0));
  const turns = [...completedDesc.reverse(), ...runningAsc];

  let totalDurationMs = 0;
  let totalTokens = 0;
  const engines = new Set<string>();
  const fileMap = new Map<string, ChangedFile>();
  for (const turn of turns) {
    totalDurationMs += turn._isRunning ? turn.elapsed_ms || 0 : turn.duration_ms || 0;
    if (turn.token_usage_scope !== "thread") {
      totalTokens += turn.token_usage?.total_tokens || 0;
    }
    engines.add(shortTurnEngineTag(turn));
    for (const cf of turn.changed_files || []) {
      fileMap.set(cf.path, cf);
    }
  }
  return {
    turns,
    totalDurationMs,
    totalTokens,
    hasMixedEngines: engines.size > 1,
    hasActiveTurn: runningAsc.length > 0,
    latestCallId: turns[turns.length - 1]?.call_id || anchor?.call_id || "",
    allChangedFiles: [...fileMap.values()],
  };
}

function renderRecord(
  rec: TelemetryRecord | null,
  isRunning: boolean,
  force = false,
  recoveredQuota = false,
  turnBundle: ScopedTurnBundle | null = null,
): void {
  renderStatusBanner(isRunning);
  const canMessage = Boolean(app.getHostCapabilities()?.message);
  const isOwnedByCurrentSession = Boolean(rec && currentSessionKey && rec.session_key === currentSessionKey);
  const activeOrdered = (snapshot?.active_calls || []).slice().sort((a, b) => a.call_id.localeCompare(b.call_id));
  const activeCycleIdx = rec ? activeOrdered.findIndex((c) => c.call_id === rec.call_id) : -1;
  const recSessionTitle = rec?.session_key ? snapshot?.session_titles?.[rec.session_key] || "" : "";
  const planExpanded = rec ? expandedPlanCallIds.has(rec.call_id) : false;
  const stepsExpanded = rec ? expandedStepsCallIds.has(rec.call_id) : false;
  const resultExpanded = rec ? expandedResultCallId === rec.call_id : false;
  const turnsSig = turnBundle
    ? turnBundle.turns.map((x) => [x.call_id, x._isRunning ? "running" : x.status, x.engine || "codex", x.duration_ms || 0, x.token_usage?.total_tokens || 0])
    : [];
  const sig = rec
    ? JSON.stringify([
        telemetryViewMode,
        currentSessionKey || "",
        currentSessionTitle || "",
        recSessionTitle,
        isOwnedByCurrentSession,
        isRunning,
        rec.call_id,
        rec.tool || "",
        rec.engine || "",
        rec.profile_id || "",
        rec.review_round ?? "",
        activeOrdered.length,
        activeCycleIdx,
        rec.status,
        rec.model,
        rec.reasoning_effort,
        rec.duration_ms,
        rec.progress_note,
        rec.summary_preview || "",
        rec.error,
        rec.wrapup_summary || "",
        rec.wrapup_owner || "",
        rec.resets_at || "",
        computeProgressSignature(rec),
        planExpanded,
        stepsExpanded,
        resultExpanded,
        turnsSig,
        rec.changed_files?.length || 0,
        turnBundle?.allChangedFiles.length || 0,
      ])
    : JSON.stringify([
        "empty",
        telemetryViewMode,
        currentSessionKey || "",
        currentSessionTitle || "",
        Boolean(prefsData.codex_enabled),
        prefsData.default_profile || "auto",
        prefsData.collaboration_intensity || "standard",
        prefsData.default_autonomy || "checkpoint",
        Boolean(prefsData.quota_elasticity?.enabled),
        prefsData.quota_elasticity?.mode || "balanced",
        Boolean(inFlightSessionSave),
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
  const heroEl = document.getElementById("sb-hero");
  const heroModelEl = document.getElementById("sb-hero-model");
  const heroModelNameEl = document.getElementById("sb-hero-model-name");
  const heroEffortEl = document.getElementById("sb-hero-effort");
  const turnStripEl = document.getElementById("sb-turn-strip");
  const countEl = document.getElementById("sb-count");
  const phaseEl = document.getElementById("sb-phase");
  const copyBtn = document.getElementById("sb-copy-thread") as HTMLButtonElement | null;
  const tagsEl = document.getElementById("sb-task-tags");
  const titleEl = document.getElementById("sb-title");
  const metaEl = document.getElementById("sb-meta");
  const promptEl = document.getElementById("sb-prompt");
  const progEl = document.getElementById("sb-progress");
  const stepsEl = document.getElementById("sb-steps");
  const summaryEl = document.getElementById("sb-summary");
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
    hasActiveExecution = false;
    currentCwd = "";
    currentThreadId = "";
    currentSummaryText = "";
    if (copyBtn) copyBtn.hidden = true;
    if (countEl) {
      countEl.hidden = true;
      countEl.textContent = "";
    }
    const matchedLiveQ = getMatchedLiveCodexQuota();
    const guardInfo = matchedLiveQ?.quota_guard;
    const isGuardPaused = Boolean(
      prefsData.codex_enabled &&
        guardInfo?.paused &&
        !isCodexWindowResetStale(guardInfo.resets_at, matchedLiveQ?.fetched_at),
    );
    const isUnboundDefaultOff = !currentSessionKey && !prefsData.codex_enabled;
    const idleTone = isUnboundDefaultOff
      ? "var(--fg-muted)"
      : !prefsData.codex_enabled
        ? "var(--fg-warn)"
        : isGuardPaused
          ? "var(--fg-err)"
          : "var(--fg-ok)";
    cardEl?.style.setProperty("--sb-phase", idleTone);
    if (heroEl) {
      heroEl.dataset.phase = "idle";
      heroEl.dataset.live = "false";
    }
    if (heroModelEl) heroModelEl.hidden = true;
    if (heroModelNameEl) {
      heroModelNameEl.textContent = "";
      heroModelNameEl.removeAttribute("data-step-tip");
    }
    if (heroEffortEl) {
      heroEffortEl.textContent = "";
      heroEffortEl.hidden = true;
    }
    if (turnStripEl) {
      turnStripEl.hidden = true;
      setElementHtmlIfChanged(turnStripEl, "");
    }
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
      promptEl.removeAttribute("data-step-tip");
      const idleMsg = isUnboundDefaultOff
        ? t("sbSessionUnboundDefaultDesc")
        : !prefsData.codex_enabled
          ? t("sbCodexDisabledDesc")
          : isGuardPaused
            ? t("orbGuardPausedSub")
            : recoveredQuota && typeof quotaData?.primary?.remaining_percent === "number"
              ? t("sbQuotaRecoveredIdle", { pct: quotaData.primary.remaining_percent })
              : telemetryViewMode === "all"
                ? t("sbAllIdleNoCall")
                : currentSessionKey
                  ? t("sbSessionIdleNoCall")
                  : t("sbSessionReadyUnboundHint");
      setElementHtmlIfChanged(promptEl, idleMsg ? `<span class="sb-prompt-text">${escapeHtml(idleMsg)}</span>` : "");
    }
    setElementHtmlIfChanged(tagsEl, renderSourceTagChip(null, false));
    setElementHtmlIfChanged(progEl, "");
    setElementHtmlIfChanged(
      stepsEl,
      renderSidebarReadyCard({
        codexEnabled: prefsData.codex_enabled === true,
        quotaUnavailable: isSidebarCodexQuotaUnavailable(),
        prefs: prefsData,
        quota: quotaData,
        domainProfiles: sidebarDomainProfiles,
        engines: sbEnginesData,
        busy: Boolean(inFlightSessionSave),
      }),
    );
    setElementHtmlIfChanged(summaryEl, "");
    setElementHtmlIfChanged(filesEl, "");
    setElementHtmlIfChanged(errEl, "");
    setElementHtmlIfChanged(
      footEl,
      telemetryViewMode === "session" && !currentSessionKey && canMessage
        ? `<div class="foot-top"><span></span><button type="button" class="btn btn-subtle" id="sb-sync-session" title="${escapeHtml(t("sbSyncSessionTitle"))}">${ICONS.refresh}<span>${escapeHtml(t("sbSyncSessionBtn"))}</span></button></div>`
        : "",
    );
    refreshStepTip();
    return;
  }

  displayedRecord = rec;
  currentCwd = rec.cwd || "";
  currentThreadId = rec.thread_id || "";
  if (copyBtn) copyBtn.hidden = !currentThreadId;

  const steps = rec.steps || [];
  const isCancelled = !isRunning && rec.status === "cancelled";
  const phase = isCancelled ? "idle" : resolveOrbPhase(isRunning, rec.status, steps, rec.current_stage);
  const tone = isCancelled ? "var(--fg-muted)" : phaseColor(phase);
  livePhase = phase;
  orb?.setState(phase);
  cardEl?.classList.toggle("fg-live-glow", isRunning);
  cardEl?.classList.remove("is-unbound");
  cardEl?.style.setProperty("--sb-phase", tone);
  if (heroEl) {
    heroEl.dataset.phase = isCancelled ? "cancelled" : phase;
    heroEl.dataset.live = String(isRunning);
  }

  if (countEl) {
    countEl.hidden = true;
    countEl.textContent = "";
  }
  if (phaseEl) {
    phaseEl.hidden = true;
  }

  if (tagsEl) {
    const tagParts: string[] = [];
    const proj = projectBasename(rec.cwd);
    const sessionTitle =
      recSessionTitle ||
      (isOwnedByCurrentSession ? getBoundSessionDisplayLabel() || currentSessionTitle : "") ||
      "";
    const crumbLabel = [proj, sessionTitle && sessionTitle !== proj ? sessionTitle : ""]
      .filter(Boolean)
      .join(" / ") || (telemetryViewMode === "session" ? t("sbSourceThisChatTag") : t("sbSourceOtherChatTag"));
    const dotCls = isRunning
      ? ""
      : rec.status === "completed"
        ? "is-ok"
        : rec.status === "waiting_reset"
          ? "is-warn"
          : rec.status === "cancelled" || rec.status === "handed_back"
            ? "is-muted"
            : "is-err";
    tagParts.push(
      `<span class="sb-session-crumb" title="${escapeHtml(rec.cwd || crumbLabel)}"><span class="sb-session-crumb-dot ${dotCls}" aria-hidden="true"></span><span class="sb-session-crumb-text">${escapeHtml(crumbLabel)}</span></span>`,
    );
    const roleChip = renderTaskRoleChip(rec);
    if (roleChip) tagParts.push(roleChip);
    const engBadge = engineShortBadgeLabel(rec.engine, sbEnginesData);
    if (engBadge) {
      tagParts.push(`<span class="sb-chip is-mode-auto mono">${escapeHtml(engBadge)}</span>`);
    }
    setElementHtmlIfChanged(tagsEl, tagParts.join(""));
  }

  if (isRunning) {
    liveCallId = rec.call_id;
    liveStartMono = performance.now() - (rec.elapsed_ms || 0);
    const elapsed = formatDuration(rec.elapsed_ms || 0);
    if (titleEl) titleEl.textContent = phaseTitle(phase, elapsed);
    if (metaEl) metaEl.textContent = "";
  } else {
    liveStartMono = null;
    liveCallId = null;
    if (titleEl) titleEl.textContent = isCancelled ? t("phaseCancelled") : phaseBadgeLabel(phase);
    if (metaEl) metaEl.textContent = formatDuration(rec.duration_ms);
  }

  const modelLabel = rec.model && rec.model !== "unknown" ? rec.model : "default";
  const effortLabel = rec.reasoning_effort && rec.reasoning_effort !== "unknown" ? rec.reasoning_effort : "";
  if (heroModelEl && heroModelNameEl && heroEffortEl) {
    heroModelEl.hidden = false;
    heroModelNameEl.textContent = modelLabel;
    heroModelNameEl.setAttribute("data-step-tip", effortLabel ? `${modelLabel} · ${effortLabel}` : modelLabel);
    heroEffortEl.textContent = effortLabel;
    heroEffortEl.hidden = !effortLabel;
  }

  if (turnStripEl) {
    if (turnBundle && turnBundle.turns.length > 1) {
      turnStripEl.hidden = false;
      const summaryLeft = t("sbSessionTotals", {
        turns: turnBundle.turns.length,
        dur: formatDuration(turnBundle.totalDurationMs),
      });
      const summaryRight = turnBundle.totalTokens > 0 ? formatTokens(turnBundle.totalTokens) : "";
      const returnLiveBtn =
        hasActiveExecution && !isRunning
          ? `<button type="button" class="sb-return-live" data-return-live="1">● ${escapeHtml(t("sbReturnLiveBtn"))}</button>`
          : "";
      const chips = turnBundle.turns
        .map((turn, idx) => {
          const selected = turn.call_id === rec.call_id;
          const stClass = turn._isRunning
            ? "st-running"
            : turn.status === "completed"
              ? "st-ok"
              : turn.status === "cancelled" || turn.status === "handed_back" || turn.status === "waiting_reset"
                ? ""
                : "st-err";
          const stSymbol = turn._isRunning
            ? "●"
            : turn.status === "completed"
              ? "✓"
              : turn.status === "cancelled" || turn.status === "handed_back" || turn.status === "waiting_reset"
                ? "–"
                : "×";
          const srcLabel = shortTurnEngineTag(turn);
          const srcPart = turnBundle.hasMixedEngines
            ? `<span class="turn-src">${escapeHtml(srcLabel)}</span>`
            : "";
          const tip = turn.prompt_preview
            ? `${t("sbTurnTitlePrefix", { n: idx + 1 })} (${srcLabel}): ${turn.prompt_preview}`
            : `${t("sbTurnTitlePrefix", { n: idx + 1 })} (${srcLabel})`;
          return `<button type="button" class="sb-turn-chip ${stClass} ${selected ? "is-selected" : ""}" data-turn-call="${escapeHtml(turn.call_id)}" title="${escapeHtml(tip)}">
            <span>${escapeHtml(t("sbTurnChip", { n: idx + 1 }))}</span>${srcPart}
            <span class="turn-st">${stSymbol}</span>
          </button>`;
        })
        .join("");
      setElementHtmlIfChanged(
        turnStripEl,
        `<div class="sb-turn-meta">
          <span>${escapeHtml(summaryLeft)}</span>
          <span class="sb-turn-meta-right">
            ${returnLiveBtn}
            ${summaryRight ? `<span class="mono tabular">${escapeHtml(summaryRight)}</span>` : ""}
          </span>
        </div>
        <div class="sb-turn-chips">${chips}</div>`,
      );
    } else {
      turnStripEl.hidden = true;
      setElementHtmlIfChanged(turnStripEl, "");
    }
  }

  if (promptEl) {
    const promptDisp = formatDisplayPrompt(rec);
    const promptText = promptDisp.text || "";
    setElementHtmlIfChanged(promptEl, promptText ? `<span class="sb-prompt-text">${escapeHtml(promptText)}</span>` : "");
    promptEl.removeAttribute("title");
    if (promptText) {
      promptEl.setAttribute("data-step-tip", promptDisp.tooltip || promptText);
    } else {
      promptEl.removeAttribute("data-step-tip");
    }
  }

  // Only show progress block when running OR when a real plan exists (skip redundant static bar on completed non-plan runs).
  const hasRealPlan = Boolean((rec.plan_total && rec.plan_total > 0) || (rec.plan && rec.plan.length > 0));
  const showProgressBlock = Boolean(isRunning || hasRealPlan);
  setElementHtmlIfChanged(
    progEl,
    showProgressBlock
      ? renderCallProgressBlock(rec, {
          isRunning,
          tone,
          planExpanded,
        })
      : "",
  );

  const inlineStatsSummary = !showProgressBlock ? formatInlineActivitySummary(rec.activity_stats) : "";
  setElementHtmlIfChanged(
    stepsEl,
    renderCallStepsBlock(rec, {
      isRunning,
      tone,
      defaultVisible: 6,
      expanded: stepsExpanded,
      allowToggle: true,
      showHeader: true,
      headerRightText: inlineStatsSummary,
      order: "asc",
      compactRows: true,
    }),
  );

  let statusNoteHtml = "";
  let handbackRenderedSummary = false;
  if (rec.status === "handed_back") {
    const headLabel = rec.wrapup_owner === "codex" ? t("sbWrapupCardTitleCodex") : t("sbWrapupCardTitleAgy");
    const bodySummary = rec.wrapup_summary || rec.summary_preview || "";
    handbackRenderedSummary = Boolean(bodySummary);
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

  if (summaryEl) {
    currentSummaryText =
      !isRunning && !handbackRenderedSummary && rec.summary_preview ? rec.summary_preview.trim() : "";
    const summaryMarkup = currentSummaryText
      ? `<div class="sb-summary session-result">
          <div class="result-head">
            <h3 class="result-title">${ICONS.spark}<span>${escapeHtml(t("sbResultTitle"))}</span></h3>
            <button type="button" class="btn btn-subtle result-copy" id="sb-copy-result">${ICONS.copy}<span>${escapeHtml(t("sbCopyShort"))}</span></button>
          </div>
          <div class="result-body" id="sb-result-body">
            ${renderLightMarkdown(currentSummaryText)}
            <div class="result-fade"></div>
          </div>
          <button type="button" class="result-expand" id="sb-result-toggle" hidden></button>
        </div>`
      : "";
    setElementHtmlIfChanged(summaryEl, summaryMarkup);
    const bodyEl = summaryEl.querySelector<HTMLElement>("#sb-result-body");
    const toggleBtn = summaryEl.querySelector<HTMLButtonElement>("#sb-result-toggle");
    if (bodyEl && toggleBtn) {
      bodyEl.classList.remove("is-collapsed");
      const overflowing = bodyEl.scrollHeight > 152;
      const expanded = expandedResultCallId === rec.call_id;
      bodyEl.classList.toggle("is-collapsed", overflowing && !expanded);
      toggleBtn.hidden = !overflowing && !expanded;
      toggleBtn.textContent = expanded ? t("sbCollapseShort") : t("sbExpandAll");
    }
  }

  const sessionFiles = turnBundle && turnBundle.turns.length > 1 ? turnBundle.allChangedFiles : [];
  setElementHtmlIfChanged(
    filesEl,
    !isRunning && (rec.changed_files?.length || rec.changed_files_total)
      ? `<div class="sb-files"><span class="sb-files-title">${escapeHtml(t("sidebarFilesLabel"))}</span>${renderFileChips(rec.changed_files, rec.changed_files_total)}</div>`
      : !isRunning && sessionFiles.length
        ? `<div class="sb-files"><span class="sb-files-title">${escapeHtml(t("sbSessionFilesLabel", { n: sessionFiles.length }))}</span>${renderFileChips(sessionFiles)}</div>`
        : "",
  );

  if (footEl) {
    const sbNorm = String(rec.sandbox || "").toLowerCase();
    const sandboxLabel =
      sbNorm === "workspace-write" || sbNorm === "workspacewrite"
        ? t("sbSandboxWrite")
        : sbNorm === "read-only" || sbNorm === "readonly"
          ? t("sbSandboxReadOnly")
          : rec.sandbox && rec.sandbox !== "unknown"
            ? rec.sandbox
            : "";
    const actionCount = resolveHonestActionCount(rec);
    const pills = [
      sandboxLabel ? `<span class="foot-pill">${escapeHtml(sandboxLabel)}</span>` : "",
      actionCount > 0 ? `<span class="foot-pill mono tabular">${escapeHtml(t("sbStepsCount", { n: actionCount }))}</span>` : "",
    ]
      .filter(Boolean)
      .join("");

    const cycleBtn =
      telemetryViewMode === "all" && isRunning && activeOrdered.length > 1 && activeCycleIdx >= 0
        ? `<button type="button" class="btn btn-subtle" data-cycle-live="1" title="${escapeHtml(t("sbSwitchLiveTaskTitle"))}">${escapeHtml(t("sbSwitchLiveTask", { i: activeCycleIdx + 1, n: activeOrdered.length }))}</button>`
        : "";
    const canDismiss = !isRunning && (!turnBundle || rec.call_id === turnBundle.latestCallId);
    const rightAction =
      telemetryViewMode === "session" && isRunning && rec.job_id && isOwnedByCurrentSession
        ? `<button type="button" class="foot-cancel" data-cancel="${escapeHtml(rec.job_id)}">${escapeHtml(t("cancel"))}</button>`
        : canDismiss
          ? `<button type="button" class="btn btn-subtle" data-dismiss-record="${escapeHtml(rec.call_id)}" title="${escapeHtml(t("sbDismissRecordTitle"))}">${escapeHtml(t("sbDismissRecordBtn"))}</button>`
          : cycleBtn;

    let gridHtml = "";
    const u = rec.token_usage;
    if (u && (u.total_tokens > 0 || u.input_tokens > 0 || u.output_tokens > 0)) {
      const hitRate = Math.round(cacheHitRate(u, rec.engine));
      const tipDetail = [
        `${t("tokensTotal")} ${Number(u.total_tokens ?? 0).toLocaleString()}`,
        `${t("tokensInput")} ${Number(u.input_tokens ?? 0).toLocaleString()}`,
        `${t("tokensCached")} ${Number(u.cached_input_tokens ?? 0).toLocaleString()} (${hitRate}%)`,
        `${t("tokensOutput")} ${Number(u.output_tokens ?? 0).toLocaleString()}`,
        u.reasoning_output_tokens ? `${t("tokensReasoning")} ${Number(u.reasoning_output_tokens).toLocaleString()}` : "",
      ]
        .filter(Boolean)
        .join(" · ");
      const scopeHint = formatTokensWithScope(u, rec.token_usage_scope);
      const hasScopeTag = scopeHint.includes("(");
      gridHtml = `<div class="foot-grid" tabindex="0" data-step-tip="${escapeHtml(tipDetail)}">
        <div class="foot-stat">
          <span class="foot-stat-k">${escapeHtml(t("sbFootTotalTokens"))}</span>
          <span class="foot-stat-v mono tabular">${escapeHtml(formatTokens(u.total_tokens))}${hasScopeTag ? `<span class="foot-stat-sub">${escapeHtml(scopeHint.slice(scopeHint.indexOf("(")))}</span>` : ""}</span>
        </div>
        <div class="foot-stat">
          <span class="foot-stat-k">${escapeHtml(t("sbFootCached"))}</span>
          <span class="foot-stat-v mono tabular ${hitRate > 0 ? "is-ok" : ""}">${hitRate}%${u.cached_input_tokens ? `<span class="foot-stat-sub">${escapeHtml(formatTokens(u.cached_input_tokens))}</span>` : ""}</span>
        </div>
        <div class="foot-stat">
          <span class="foot-stat-k">${escapeHtml(t("sbFootOutput"))}</span>
          <span class="foot-stat-v mono tabular">${escapeHtml(formatTokens(u.output_tokens))}${u.reasoning_output_tokens ? `<span class="foot-stat-sub">R:${escapeHtml(formatTokens(u.reasoning_output_tokens))}</span>` : ""}</span>
        </div>
      </div>`;
    }

    const toolLabel = formatPublicToolName(rec.tool);
    const ctxShort = [toolLabel, shortCwd(rec.cwd)].filter(Boolean).join(" · ");
    const ctxFull = [toolLabel, rec.cwd].filter(Boolean).join(" · ");
    const topLeftHtml = isRunning
      ? `<span class="foot-clock mono tabular">${ICONS.clock}<span id="sb-elapsed">${escapeHtml(formatDuration(rec.elapsed_ms || 0))}</span></span>${pills}`
      : pills;
    setElementHtmlIfChanged(
      footEl,
      `${topLeftHtml || rightAction ? `<div class="foot-top"><div class="foot-left">${topLeftHtml}</div>${rightAction ? `<div class="foot-right">${rightAction}</div>` : ""}</div>` : ""}
      ${gridHtml}
      ${ctxShort ? `<div class="foot-ctx mono" tabindex="0" data-step-tip="${escapeHtml(ctxFull)}">${escapeHtml(ctxShort)}</div>` : ""}`,
    );
  }
  refreshStepTip();
}

function resolveDisplayedTurn(
  defaultRec: TelemetryRecord,
  defaultRunning: boolean,
  activeCalls: TelemetryRecord[],
  historyCalls: TelemetryRecord[],
): { rec: TelemetryRecord; isRunning: boolean; bundle: ScopedTurnBundle } {
  const effectiveHistory =
    selectedTurnCallId &&
    pinnedTurnRecord &&
    pinnedTurnRecord.call_id === selectedTurnCallId &&
    !activeCalls.some((r) => r.call_id === selectedTurnCallId) &&
    !historyCalls.some((r) => r.call_id === selectedTurnCallId)
      ? [...historyCalls, pinnedTurnRecord]
      : historyCalls;
  const pinnedAnchor = selectedTurnCallId
    ? activeCalls.find((r) => r.call_id === selectedTurnCallId) ||
      effectiveHistory.find((r) => r.call_id === selectedTurnCallId) ||
      null
    : null;
  const bundle = collectScopedTurns(pinnedAnchor || defaultRec, activeCalls, effectiveHistory);
  hasActiveExecution =
    bundle.hasActiveTurn ||
    defaultRunning ||
    (telemetryViewMode === "all"
      ? activeCalls.length > 0
      : Boolean(currentSessionKey && activeCalls.some((r) => r.session_key === currentSessionKey)));
  if (selectedTurnCallId) {
    const picked = bundle.turns.find((x) => x.call_id === selectedTurnCallId);
    if (picked) {
      pinnedTurnRecord = picked;
      return { rec: picked, isRunning: picked._isRunning, bundle };
    }
    selectedTurnCallId = null;
    pinnedTurnRecord = null;
  }
  return { rec: defaultRec, isRunning: defaultRunning, bundle };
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
      const resolved = resolveDisplayedTurn(scopedActive, true, activeCalls, historyCalls);
      renderRecord(resolved.rec, resolved.isRunning, force, false, resolved.bundle);
      return;
    }
    const scopedLatest = historyCalls.find((r) => r.session_key === currentSessionKey) || null;
    if (scopedLatest && (scopedLatest.call_id === dismissedRecordId || isSidebarQuotaFailureRecovered(scopedLatest))) {
      renderRecord(null, false, force, isSidebarQuotaFailureRecovered(scopedLatest));
      return;
    }
    if (scopedLatest) {
      const resolved = resolveDisplayedTurn(scopedLatest, false, activeCalls, historyCalls);
      renderRecord(resolved.rec, resolved.isRunning, force, false, resolved.bundle);
      return;
    }
    renderRecord(null, false, force);
    return;
  }

  if (!snapshot) {
    renderRecord(null, false, force);
    return;
  }
  const effBinding = getEffectiveCodexBinding();
  const expectedQuotaAccId =
    effBinding.mode === "pinned"
      ? effBinding.effectiveAccountId || effBinding.pinnedAccountId || null
      : effBinding.effectiveAccountId || accountPoolData?.active_account_id || null;
  if (
    snapshot.quota &&
    (!quotaData ||
      (quotaData.account_id && expectedQuotaAccId && quotaData.account_id !== expectedQuotaAccId) ||
      (snapshot.quota.fetched_at ?? 0) > (quotaData.fetched_at ?? 0)) &&
    (!expectedQuotaAccId ||
      !snapshot.quota.account_id ||
      snapshot.quota.account_id === expectedQuotaAccId)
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
    const resolved = resolveDisplayedTurn(selected, true, activeCalls, historyCalls);
    renderRecord(resolved.rec, resolved.isRunning, force, false, resolved.bundle);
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
      const resolved = resolveDisplayedTurn(fallbackRecent, false, activeCalls, historyCalls);
      renderRecord(resolved.rec, resolved.isRunning, force, false, resolved.bundle);
      return;
    }
    renderRecord(null, false, force, true);
    return;
  }
  if (latest) {
    const resolved = resolveDisplayedTurn(latest, false, activeCalls, historyCalls);
    renderRecord(resolved.rec, resolved.isRunning, force, false, resolved.bundle);
    return;
  }
  renderRecord(null, false, force);
}

function scheduleSidebarTelemetryPoll(fastRetry = false): void {
  if (telemetryPollTimer !== null) {
    window.clearTimeout(telemetryPollTimer);
    telemetryPollTimer = null;
  }
  if (document.hidden || lifecycleAbort.signal.aborted) return;
  // Keep 1s real-time polling while ANY task in scope is running even when inspecting history or unfocused.
  const delayMs = hasActiveExecution || liveCallId || fastRetry ? 1000 : sbWindowFocused ? 3500 : 8000;
  telemetryPollTimer = window.setTimeout(() => {
    telemetryPollTimer = null;
    if (!document.hidden && !lifecycleAbort.signal.aborted) {
      void fetchTelemetry(false);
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
  if (profileCreatorDraft || agentCreatorDraft) {
    profileCreatorDraft = null;
    agentCreatorDraft = null;
    if (activeDrawer === "model") renderDrawer();
  }
  void fetchPrefs(switchedSession, { force: true });
  refreshQuotaDecisionsScoped(true);
  renderState(true);
  void fetchTelemetry(true);
  return true;
}

function reconcileSidebarForeground(rawInvocation: unknown, rawView: unknown): boolean {
  const normInv = normalizeSidebarInvocation(rawInvocation);
  const normView = normalizeSidebarView(rawView);
  if (inFlightSessionSave) {
    if (normInv && normInv.seq > lastSeenInvocationSeq) {
      pendingInvocationWhileSaving = normInv;
    }
    if (normView && normView.mtime_us > lastSeenViewMtimeUs) {
      pendingViewWhileSaving = normView;
    }
    return false;
  }
  const effectiveBoundKey = hostBoundSessionKey ?? currentSessionKey ?? null;
  const arb = arbitrateSidebarForegroundEvents({
    invocation: normInv,
    view: normView,
    lastSeenInvocationSeq,
    invocationInitialized: invocationSyncInitialized,
    lastSeenViewKey,
    lastSeenViewMtimeUs,
    viewInitialized: viewSyncInitialized,
    lastInvocationStartedAtMs: lastAppliedInvocationMs,
    hostContextSessionKey,
    hostBoundSessionKey: effectiveBoundKey,
    pageBootMs,
  });
  invocationSyncInitialized = arb.nextInvocationInitialized;
  lastSeenInvocationSeq = arb.nextSeenInvocationSeq;
  viewSyncInitialized = arb.nextViewInitialized;
  lastSeenViewKey = arb.nextSeenViewKey;
  lastSeenViewMtimeUs = arb.nextSeenViewMtimeUs;
  lastAppliedInvocationMs = arb.nextLastInvocationStartedAtMs;

  if (arb.action.kind === "none") {
    return false;
  }
  if (arb.action.kind === "invocation_refresh") {
    if (!hostBoundSessionKey && currentSessionKey === arb.action.sessionKey) {
      commitSessionKey(arb.action.sessionKey, "explicit", { isHostConfirmed: true });
    }
    if (profileCreatorDraft || agentCreatorDraft) {
      profileCreatorDraft = null;
      agentCreatorDraft = null;
      if (activeDrawer === "model") renderDrawer();
      void syncConversationContext(prefsData);
    }
    void fetchPrefs(false, { force: true });
    refreshQuotaDecisionsScoped(true);
    return false;
  }
  const targetKey = arb.action.sessionKey;
  const prevBoundKey = hostBoundSessionKey;
  const switchedSession = prevBoundKey !== targetKey;
  const changed = commitSessionKey(targetKey, "explicit", { isHostConfirmed: true });
  bumpBindingGeneration(telemetryViewMode === "session" && (changed || switchedSession));
  prefsReqSeq += 1;
  suppressTempReplayForKey = targetKey;
  if (switchedSession) {
    draftSessionKey = null;
    if (pendingConfigSync && pendingConfigSync.sessionKey !== targetKey) {
      pendingConfigSync = null;
    }
  }
  if (
    (profileCreatorDraft || agentCreatorDraft) &&
    (arb.action.kind === "invocation_bind" || (switchedSession && prevBoundKey !== null))
  ) {
    profileCreatorDraft = null;
    agentCreatorDraft = null;
    if (activeDrawer === "model") renderDrawer();
    void syncConversationContext(prefsData);
  } else if (prevBoundKey === null && targetKey) {
    if (profileCreatorDraft && profileCreatorDraft.sessionKey === null) {
      profileCreatorDraft = { sessionKey: targetKey };
    }
    if (agentCreatorDraft && agentCreatorDraft.sessionKey === null) {
      agentCreatorDraft = { sessionKey: targetKey };
    }
  }
  void fetchPrefs(switchedSession, { force: true });
  refreshQuotaDecisionsScoped(true);
  renderState(true);
  void fetchTelemetry(true);
  return true;
}

function flushPendingInvocationAfterSave(): void {
  if (inFlightSessionSave) return;
  const queuedInv = pendingInvocationWhileSaving;
  const queuedView = pendingViewWhileSaving;
  pendingInvocationWhileSaving = null;
  pendingViewWhileSaving = null;
  if (queuedInv || queuedView) {
    reconcileSidebarForeground(queuedInv, queuedView);
  }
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
    const clearedDraft = Boolean(profileCreatorDraft || agentCreatorDraft);
    if (clearedDraft) {
      profileCreatorDraft = null;
      agentCreatorDraft = null;
      if (activeDrawer === "model") renderDrawer();
    }
    if ((prefsLoaded && clearedPending) || clearedDraft) {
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
  if ((profileCreatorDraft || agentCreatorDraft) && (switchedSession || decision.sessionKey === hostBoundSessionKey)) {
    profileCreatorDraft = null;
    agentCreatorDraft = null;
    if (activeDrawer === "model") renderDrawer();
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
    if (force) {
      lastTelemetryRevision = null;
    }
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
    if (!force && !activationProbeOnly && lastTelemetryRevision && snapshot) {
      args.revision = lastTelemetryRevision;
    }
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_GET_TELEMETRY,
      arguments: args,
    });
    if (seq !== telemetryReqSeq || gen !== bindingGeneration || telemetryViewMode !== mode) return;
    if (mode === "session" && boundKey && currentSessionKey !== boundKey) return;
    if (!res?.isError) {
      const rawData = extractStructuredPayload<TelemetrySnapshot>(res);
      if (rawData) {
        if (rawData.unchanged === true) {
          if (typeof rawData.revision === "string" && rawData.revision) {
            lastTelemetryRevision = rawData.revision;
          }
          loadedOk = true;
          return;
        }
        const data = normalizeTelemetrySnapshot(rawData);
        lastTelemetryRevision = typeof data.revision === "string" && data.revision ? data.revision : null;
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
        if (reconcileSidebarForeground(data.last_invocation, data.last_view)) {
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
      name: MCP_TOOLS.PROFILES,
      arguments: { action: "list" },
    });
    const data = extractStructuredPayload<{ profiles?: DomainProfilePayload[] }>(res);
    if (Array.isArray(data?.profiles) && !res?.isError) {
      sidebarDomainProfiles = data.profiles;
      renderEffectiveStatusBar();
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
  const pinned = typeof prefsData.codex_account_id === "string" ? prefsData.codex_account_id.trim() : "";
  if (pinned) return pinned;
  const boundEff = typeof accountPoolData?.account_binding?.effective_account_id === "string"
    ? accountPoolData.account_binding.effective_account_id.trim()
    : "";
  if (boundEff) return boundEff;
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
  const pinnedId = typeof prefsData.codex_account_id === "string" && prefsData.codex_account_id.trim()
    ? prefsData.codex_account_id.trim()
    : null;
  const candidateNext = pinnedId || nextPool?.account_binding?.effective_account_id || nextPool?.active_account_id || nextActiveId;
  const effectiveNext = typeof candidateNext === "string" && candidateNext.trim() ? candidateNext.trim() : null;
  const prevCommitted = committedCodexAccountId || null;
  const prevPoolAcc =
    typeof accountPoolData?.account_binding?.effective_account_id === "string" && accountPoolData.account_binding.effective_account_id.trim()
      ? accountPoolData.account_binding.effective_account_id.trim()
      : typeof accountPoolData?.active_account_id === "string" && accountPoolData.active_account_id.trim()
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
      const expectedAccId = currentActiveCodexAccountId();
      if (
        expectedAccId &&
        data.account_id &&
        data.account_id !== expectedAccId &&
        !prefsData.codex_account_id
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
    const poolArgs: Record<string, unknown> = {};
    if (currentSessionKey) poolArgs.session_key = currentSessionKey;
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_ACCOUNTS_STATUS, arguments: poolArgs });
    if (reqSeq !== accountPoolReqSeq) return false;
    const toolErr = extractToolError(res);
    if (toolErr) {
      accountPoolError = toolErr;
    } else {
      const data = extractStructuredPayload<AccountPoolPayload>(res);
      if (data) {
        const prevPoolSig = (accountPoolData?.accounts || [])
          .map((a) => `${a.id}:${a.codex_home || ""}:${a.enabled ? 1 : 0}`)
          .join("|");
        const nextPoolSig = (data.accounts || [])
          .map((a) => `${a.id}:${a.codex_home || ""}:${a.enabled ? 1 : 0}`)
          .join("|");
        const activeChanged = applyCommittedCodexAccountChange(data.active_account_id, data);
        accountPoolError = null;
        if (activeChanged || (prevPoolSig && prevPoolSig !== nextPoolSig)) {
          void fetchSidebarGlobalRules();
          void fetchSidebarPiAgentStatus();
        }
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

async function fetchSidebarGlobalRules(): Promise<void> {
  if (sbGlobalRulesBusy) return;
  const reqSeq = ++sbGlobalRulesReqSeq;
  sbGlobalRulesLoading = true;
  if (activeDrawer === "model") renderDrawer();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_GLOBAL_RULES,
      arguments: { action: "status", scope: "all" },
    });
    if (reqSeq !== sbGlobalRulesReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      sbGlobalRulesError = toolErr;
    } else {
      const data = extractStructuredPayload<GlobalRulesPayload>(res);
      if (data) {
        sbGlobalRulesData = data;
        sbGlobalRulesError = null;
      }
    }
  } catch (err) {
    if (reqSeq !== sbGlobalRulesReqSeq) return;
    sbGlobalRulesError = extractToolError(null, err) || "Unavailable";
  } finally {
    if (reqSeq === sbGlobalRulesReqSeq) {
      sbGlobalRulesLoading = false;
      if (activeDrawer === "model") renderDrawer();
    }
  }
}

async function runSidebarGlobalRulesAction(action: "apply" | "adopt_manual" | "remove"): Promise<void> {
  if (sbGlobalRulesBusy) return;
  const reqSeq = ++sbGlobalRulesReqSeq;
  sbGlobalRulesBusy = true;
  sbGlobalRulesError = null;
  if (activeDrawer === "model") renderDrawer();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_GLOBAL_RULES,
      arguments: { action, scope: "all" },
    });
    if (reqSeq !== sbGlobalRulesReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      sbGlobalRulesError = toolErr;
      showToast(t("antiDefToastFailed", { msg: toolErr }), true);
    } else {
      const data = extractStructuredPayload<GlobalRulesPayload>(res);
      if (data) {
        sbGlobalRulesData = data;
        sbGlobalRulesError = null;
        const toast = formatGlobalRulesActionToast(action, data);
        showToast(toast.text, toast.isError);
      }
    }
  } catch (err) {
    if (reqSeq !== sbGlobalRulesReqSeq) return;
    const msg = extractToolError(null, err) || "Unavailable";
    sbGlobalRulesError = msg;
    showToast(t("antiDefToastFailed", { msg }), true);
  } finally {
    if (reqSeq === sbGlobalRulesReqSeq) {
      sbGlobalRulesBusy = false;
      if (activeDrawer === "model") renderDrawer();
    }
  }
}

async function fetchSidebarPiAgentStatus(): Promise<void> {
  if (sbPiAgentBusy) return;
  const reqSeq = ++sbPiAgentReqSeq;
  sbPiAgentLoading = true;
  if (activeDrawer === "model") renderDrawer();
  try {
    const args: Record<string, unknown> = { action: "status" };
    if (currentSessionKey) args.session_key = currentSessionKey;
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_PI_AGENT,
      arguments: args,
    });
    if (reqSeq !== sbPiAgentReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      sbPiAgentError = toolErr;
    } else {
      const data = extractStructuredPayload<PiAgentStatusPayload>(res);
      if (data) {
        sbPiAgentData = data;
        if (Array.isArray(data.engines)) sbEnginesData = data.engines;
        if (typeof data.engines_revision === "number") sbEnginesRevision = data.engines_revision;
        sbPiAgentError = null;
        renderEffectiveStatusBar();
      }
    }
  } catch (err) {
    if (reqSeq !== sbPiAgentReqSeq) return;
    sbPiAgentError = extractToolError(null, err) || "Unavailable";
  } finally {
    if (reqSeq === sbPiAgentReqSeq) {
      sbPiAgentLoading = false;
      if (activeDrawer === "model") renderDrawer();
    }
  }
}

async function runSidebarCodexRuntimeAction(
  action: "setup_codex" | "remove_managed_codex",
): Promise<void> {
  if (sbCodexInstallBusy) return;
  const reqSeq = ++sbCodexInstallReqSeq;
  const reqSessionKey = currentSessionKey;
  sbCodexInstallBusy = true;
  sbCodexInstallError = null;
  if (activeDrawer === "model") renderDrawer();
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_PI_AGENT,
      arguments: {
        action,
        ...(reqSessionKey ? { session_key: reqSessionKey } : {}),
      },
    });
    if (reqSeq !== sbCodexInstallReqSeq) return;
    if (reqSessionKey !== currentSessionKey) {
      void fetchSidebarPiAgentStatus();
      return;
    }
    const toolErr = extractToolError(res);
    if (toolErr) {
      sbCodexInstallError = toolErr;
      showToast(t("codexRtToastFailed", { msg: toolErr }), true);
    } else {
      const payload = extractStructuredPayload<PiAgentActionPayload>(res);
      if (payload?.status) {
        sbPiAgentData = payload.status;
        if (Array.isArray(payload.status.engines)) sbEnginesData = payload.status.engines;
        if (typeof payload.status.engines_revision === "number") sbEnginesRevision = payload.status.engines_revision;
      }
      if (payload?.codex_runtime && sbPiAgentData) {
        sbPiAgentData = { ...sbPiAgentData, codex_runtime: payload.codex_runtime };
      }
      if (Array.isArray(payload?.engines)) sbEnginesData = payload.engines;
      if (typeof payload?.engines_revision === "number") sbEnginesRevision = payload.engines_revision;
      if (!payload?.ok) {
        const msg = payload?.error || payload?.message || "Invalid response";
        sbCodexInstallError = msg;
        showToast(t("codexRtToastFailed", { msg }), true);
      } else {
        sbCodexInstallError = null;
        if (action === "remove_managed_codex") {
          showToast(t("codexRtToastRemoved"));
        } else {
          const authReady = Boolean(payload?.codex_runtime?.auth_ready ?? payload?.status?.codex_runtime?.auth_ready);
          showToast(authReady ? t("codexRtToastInstalled") : t("codexRtToastInstalledNeedAuth"));
        }
      }
    }
  } catch (err) {
    if (reqSeq !== sbCodexInstallReqSeq || reqSessionKey !== currentSessionKey) return;
    const msg = extractToolError(null, err) || "Unavailable";
    sbCodexInstallError = msg;
    showToast(t("codexRtToastFailed", { msg }), true);
  } finally {
    if (reqSeq === sbCodexInstallReqSeq) {
      sbCodexInstallBusy = false;
      renderEffectiveStatusBar();
      if (activeDrawer === "model") renderDrawer();
    }
  }
}

async function runSidebarPiAgentAction(
  kind: "setup_and_use" | "reinstall" | "sync_auth" | "remove_managed",
): Promise<void> {
  if (sbPiAgentBusy) return;
  const reqSeq = ++sbPiAgentReqSeq;
  const reqGen = bindingGeneration;
  sbPiAgentBusy = true;
  sbPiAgentError = null;
  sbAccOpen.pi = true;
  if (activeDrawer === "model") renderDrawer();
  const sk = currentSessionKey || ensureSessionKeyForWrite();
  const toolArgs =
    kind === "setup_and_use"
      ? { action: "setup", switch_to_pi: true, session_key: sk }
      : kind === "reinstall"
        ? { action: "setup", force_reinstall: true, session_key: sk }
        : { action: kind, session_key: sk };
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.CODEX_APP_PI_AGENT,
      arguments: toolArgs,
    });
    if (reqSeq !== sbPiAgentReqSeq) return;
    const isSameSession = reqGen === bindingGeneration && (!currentSessionKey || currentSessionKey === sk);
    const toolErr = extractToolError(res);
    if (toolErr) {
      sbPiAgentError = toolErr;
      showToast(t("piToastFailed", { msg: toolErr }), true);
    } else {
      const payload = extractStructuredPayload<PiAgentActionPayload>(res);
      if (payload?.status) {
        sbPiAgentData = payload.status;
        if (Array.isArray(payload.status.engines)) sbEnginesData = payload.status.engines;
        if (typeof payload.status.engines_revision === "number") sbEnginesRevision = payload.status.engines_revision;
      }
      if (Array.isArray(payload?.engines)) {
        sbEnginesData = payload.engines;
      }
      if (typeof payload?.revision === "number") {
        sbEnginesRevision = payload.revision;
      }
      if (payload && !payload.ok) {
        const msg = payload.error || payload.message || "error";
        sbPiAgentError = msg;
        showToast(t("piToastFailed", { msg }), true);
      } else if (payload) {
        sbPiAgentError = null;
        if (payload.switched_to_pi) {
          if (isSameSession) {
            prefsData.execution_engine = "pi";
            draftPrefs.execution_engine = "pi";
            renderEffectiveStatusBar();
            renderState(true);
            void syncConversationContext(prefsData);
          }
          showToast(t("piToastSetupAndSwitched"));
        } else if (kind === "remove_managed") {
          if (isSameSession && payload.status?.execution_engine === "codex") {
            prefsData.execution_engine = "codex";
            draftPrefs.execution_engine = "codex";
            renderEffectiveStatusBar();
            renderState(true);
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
    if (reqSeq !== sbPiAgentReqSeq) return;
    const msg = extractToolError(null, err) || "Unavailable";
    sbPiAgentError = msg;
    showToast(t("piToastFailed", { msg }), true);
  } finally {
    if (reqSeq === sbPiAgentReqSeq) {
      sbPiAgentBusy = false;
      if (activeDrawer === "model") renderDrawer();
    }
  }
}

async function fetchTiboStatus(force = false): Promise<void> {
  if (tiboChecking || tiboDismissInFlight > 0) {
    tiboPendingRefresh = true;
    tiboPendingForce = tiboPendingForce || force;
    return;
  }
  const reqSeq = ++tiboReqSeq;
  tiboChecking = true;
  if (activeDrawer === "quota") renderDrawer();
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_TIBO_STATUS, arguments: { force } });
    const data = extractStructuredPayload<TiboMonitorPayload>(res);
    if (data && reqSeq === tiboReqSeq) {
      tiboData = data;
      renderTiboAlertBanner();
    }
  } catch {
    // Ignore transient monitor failures.
  } finally {
    tiboChecking = false;
    if (activeDrawer === "quota" && !isEditingDrawer()) renderDrawer();
    if (tiboPendingRefresh && tiboDismissInFlight === 0) {
      const nextForce = tiboPendingForce;
      tiboPendingRefresh = false;
      tiboPendingForce = false;
      void fetchTiboStatus(nextForce);
    }
  }
}

function maybeAutoEnableCodexOnOpen(): boolean {
  if (lifecycleAbort.signal.aborted) return false;
  const autoEnableDecision = decideSidebarAutoEnableOnOpen({
    alreadyAttempted: autoEnableOnOpenAttempted,
    isHotReload: Boolean(hotState?.reloaded),
    hasPendingToolInput: pendingToolInputGensByKey.size > 0 || pendingAnonToolInputGen !== null,
    userManuallyToggled: userManuallyToggledCodex,
    inFlightSave: Boolean(inFlightSessionSave),
    codexQuotaUnavailable: isSidebarCodexQuotaUnavailable(),
    hostBoundSessionKey,
    prefsLoaded,
    prefs: prefsData,
  });
  if (autoEnableDecision.kind === "enable_temp") {
    autoEnableOnOpenAttempted = true;
    const tempKey = ensureSessionKeyForWrite({ syntheticAuto: true });
    autoCreatedTempKey = tempKey;
    void savePrefs({ session_key: tempKey, codex_enabled: true }, { isAutoEnable: true });
    return true;
  }
  if (autoEnableDecision.kind === "enable_bound") {
    autoEnableOnOpenAttempted = true;
    if (autoEnableDecision.forceContextNotice && !autoEnableDecision.sessionKey.startsWith("conv-")) {
      pendingConfigSync = {
        sessionKey: autoEnableDecision.sessionKey,
        baseline: { ...captureConfigSyncSnapshot(prefsData), codex_enabled: false },
      };
    }
    void savePrefs({ session_key: autoEnableDecision.sessionKey, codex_enabled: true }, { isAutoEnable: true });
    return true;
  }
  if (prefsLoaded) {
    autoEnableOnOpenAttempted = true;
  }
  return false;
}

function discardSyntheticAutoTempKey(tempKey: string): void {
  if (autoCreatedTempKey !== tempKey) {
    return;
  }
  autoCreatedTempKey = null;
  void app
    .callServerTool({
      name: MCP_TOOLS.APP_SET_PREFS,
      arguments: { session_key: tempKey, reset_session_override: true },
    })
    .catch(() => {});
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
    if (lifecycleAbort.signal.aborted) return;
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
      prefsLastFetchFailed = false;
      prefsData = normalizePrefs(data);
      let switchedDefaultView = false;
      if (!hasAppliedDefaultView && !hasUserToggledView) {
        hasAppliedDefaultView = true;
        const desired: TelemetryViewMode = prefsData.sidebar_default_view === "session" ? "session" : "all";
        if (desired !== telemetryViewMode) {
          telemetryViewMode = desired;
          ++telemetryReqSeq;
          telemetryInFlightKey = null;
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
      if (!bootAutoEnablePending) {
        if (switchedDefaultView || prefsData.codex_enabled !== prevEnabled) {
          renderState(true);
          if (switchedDefaultView) {
            void fetchTelemetry(true);
          }
        } else if (!snapshot) {
          void fetchTelemetry(false);
        }
        void syncConversationContext(prefsData);
      }
    } else {
      prefsLastFetchFailed = true;
      if (resetDraft) prefsLoadFailed = true;
    }
  } catch {
    if (!lifecycleAbort.signal.aborted && seq === prefsReqSeq) {
      prefsLastFetchFailed = true;
      if (resetDraft) prefsLoadFailed = true;
    }
  } finally {
    if (!lifecycleAbort.signal.aborted && seq === prefsReqSeq) {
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
  options: {
    accountOnly?: boolean;
    dismissUpdateOnly?: boolean;
    isAutoEnable?: boolean;
    strategyOnly?: boolean;
    exhaustedOnly?: boolean;
    toastOnSuccess?: string;
  } = {},
): Promise<boolean> {
  if (lifecycleAbort.signal.aborted) return false;
  const isAccountScoped = Boolean(options.accountOnly || options.dismissUpdateOnly);
  const seq = isAccountScoped ? prefsReqSeq : ++prefsReqSeq;
  const gen = bindingGeneration;
  const saveId = isAccountScoped ? 0 : ++latestSessionSaveId;
  const prevConfigSnapshot = captureConfigSyncSnapshot(prefsData);
  const targetKey = typeof payload.session_key === "string" && payload.session_key.trim() ? payload.session_key.trim() : null;
  if (!isAccountScoped && !options.isAutoEnable && targetKey && autoCreatedTempKey === targetKey) {
    autoCreatedTempKey = null;
  }
  const saveRecord = isAccountScoped ? null : { saveId, payload: structuredClone(payload), options, targetKey };
  if (saveRecord) {
    inFlightSessionSave = saveRecord;
    if (activeDrawer === "model" || activeDrawer === "accounts") renderDrawer();
  }
  try {
    const res = await app.callServerTool({ name: MCP_TOOLS.APP_SET_PREFS, arguments: payload });
    if (saveRecord && inFlightSessionSave === saveRecord) {
      inFlightSessionSave = null;
    }
    if (lifecycleAbort.signal.aborted) return false;
    if (!isAccountScoped && (seq !== prefsReqSeq || gen !== bindingGeneration)) {
      if (
        saveRecord &&
        saveRecord.saveId === latestSessionSaveId &&
        !saveRecord.payload.reset_session_override &&
        !options.isAutoEnable &&
        targetKey &&
        targetKey.startsWith("conv-") &&
        targetKey !== autoCreatedTempKey
      ) {
        const boundTarget = pendingTempAdoptTargetByTempKey.get(targetKey);
        pendingTempAdoptTargetByTempKey.delete(targetKey);
        if (
          boundTarget &&
          boundTarget.gen === bindingGeneration &&
          hostBoundSessionKey === boundTarget.permanentKey &&
          boundTarget.permanentKey !== suppressTempReplayForKey &&
          (!res?.isError || prefsData.has_session_override)
        ) {
          // First-bind arrived while this temporary conv-* save was in flight:
          // adopt the ENTIRE accumulated temp override atomically onto the exact bound permanent key!
          const adoptedOk = await adoptTempOverrideOntoPermanent(targetKey, boundTarget.permanentKey);
          flushPendingInvocationAfterSave();
          return adoptedOk && !res?.isError;
        }
      } else if (options.isAutoEnable && targetKey && targetKey.startsWith("conv-")) {
        pendingTempAdoptTargetByTempKey.delete(targetKey);
        discardSyntheticAutoTempKey(targetKey);
      }
      if (activeDrawer === "model" || activeDrawer === "accounts") renderDrawer();
      flushPendingInvocationAfterSave();
      return false;
    }
    const data = extractStructuredPayload<UserPrefsPayload>(res);
    if (data && !res?.isError) {
      const normalized = normalizePrefs(data);
      let contextSynced = true;
      if (options.dismissUpdateOnly) {
        prefsData.dismissed_update_version = normalized.dismissed_update_version;
        draftPrefs.dismissed_update_version = normalized.dismissed_update_version;
        renderSidebarUpdateBanner();
      } else if (options.accountOnly) {
        prefsData.reset_credit_policy = structuredClone(normalized.reset_credit_policy);
        draftPrefs.reset_credit_policy = structuredClone(normalized.reset_credit_policy);
        prefsData.auto_check_update = normalized.auto_check_update;
        draftPrefs.auto_check_update = normalized.auto_check_update;
        prefsData.dismissed_update_version = normalized.dismissed_update_version;
        draftPrefs.dismissed_update_version = normalized.dismissed_update_version;
        prefsData.quota_guard_5h_min_remaining_percent = normalized.quota_guard_5h_min_remaining_percent;
        draftPrefs.quota_guard_5h_min_remaining_percent = normalized.quota_guard_5h_min_remaining_percent;
        prefsData.tibo_monitor_enabled = normalized.tibo_monitor_enabled;
        draftPrefs.tibo_monitor_enabled = normalized.tibo_monitor_enabled;
        prefsData.account_rotation_enabled = normalized.account_rotation_enabled;
        draftPrefs.account_rotation_enabled = normalized.account_rotation_enabled;
        prefsData.account_proactive_earliest_reset = normalized.account_proactive_earliest_reset;
        draftPrefs.account_proactive_earliest_reset = normalized.account_proactive_earliest_reset;
        renderSidebarUpdateBanner();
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
          draftPrefs.collaboration_intensity = normalized.collaboration_intensity;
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
      if (lifecycleAbort.signal.aborted) return false;
      renderHeaderPills();
      renderDrawer();
      renderState(true);
      if (!contextSynced) {
        showToast(t("sbContextBindFailed"));
        flushPendingInvocationAfterSave();
        return false;
      }
      if (!options.isAutoEnable) {
        showToast(options.toastOnSuccess || t("sbSavedToast"));
      }
      flushPendingInvocationAfterSave();
      return true;
    } else {
      if (lifecycleAbort.signal.aborted) return false;
      const errText = Array.isArray(res?.content)
        ? String((res.content[0] as { text?: string } | undefined)?.text || "")
        : "";
      if (activeDrawer === "model" || activeDrawer === "quota") renderDrawer();
      if (!options.isAutoEnable) {
        showToast(errText ? `${t("sbSaveFailed")}: ${errText.slice(0, 80)}` : t("sbSaveFailed"));
      }
      flushPendingInvocationAfterSave();
      return false;
    }
  } catch (err) {
    if (saveRecord && inFlightSessionSave === saveRecord) {
      inFlightSessionSave = null;
      if (!lifecycleAbort.signal.aborted && (activeDrawer === "model" || activeDrawer === "accounts")) renderDrawer();
    }
    if (lifecycleAbort.signal.aborted) return false;
    flushPendingInvocationAfterSave();
    if (!isAccountScoped && seq !== prefsReqSeq) return false;
    const msg = err instanceof Error ? err.message : String(err || "");
    const hint = msg.toLowerCase().includes("unknown tool") || msg.toLowerCase().includes("not found")
      ? `${t("sbSaveFailed")} (${t("sbSaveNeedPluginReload")})`
      : msg ? `${t("sbSaveFailed")}: ${msg.slice(0, 80)}` : t("sbSaveFailed");
    if (!options.isAutoEnable) {
      showToast(hint);
    }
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
    if (currentSessionKey) args.session_key = currentSessionKey;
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

root.addEventListener("input", (event) => {
  if (!activeDrawer) return;
  const target = event.target as HTMLInputElement | HTMLTextAreaElement | null;
  syncDraftFromDom();
  if (activeDrawer === "model") {
    renderEffectiveStatusBar();
    const hadBar = Boolean(document.querySelector(".fg-sticky-bar"));
    const needsBar = hasUnsavedModelChanges();
    if (hadBar !== needsBar) {
      const selStart = target && "selectionStart" in target ? target.selectionStart : null;
      const selId = target?.id || "";
      renderDrawer();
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
}, { signal: lifecycleAbort.signal });

root.addEventListener("change", (event) => {
  const target = event.target as HTMLInputElement | HTMLSelectElement | null;
  if (!target) return;
  syncDraftFromDom();
  if (target instanceof HTMLSelectElement && target.dataset.stageEngine) {
    const stage = target.dataset.stageEngine as StageKey;
    const nextEid = target.value.trim().toLowerCase();
    const curMap = { ...normalizeStageBindings(draftPrefs.stage_bindings) };
    if (nextEid) curMap[stage] = { engine_id: nextEid };
    else delete curMap[stage];
    draftPrefs.stage_bindings = curMap;
    renderDrawer();
    renderEffectiveStatusBar();
    const sk = ensureSessionKeyForWrite();
    void savePrefs(
      { session_key: sk, stage_bindings: { [stage]: nextEid ? { engine_id: nextEid } : null } },
      { toastOnSuccess: t("stageBindingSavedToast") },
    );
    return;
  }
  if (target instanceof HTMLSelectElement && (target.dataset.stageModel || target.dataset.stageEffort)) {
    const stage = (target.dataset.stageModel || target.dataset.stageEffort) as StageKey;
    const effEngine = target.dataset.stageEffEngine || normalizeExecutionEngine(draftPrefs.execution_engine);
    const curMap = { ...normalizeStageBindings(draftPrefs.stage_bindings) };
    const existing = curMap[stage];
    const useStageBinding = isIndependentEngine(effEngine, sbEnginesData) || Boolean(existing);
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
      renderDrawer();
      renderEffectiveStatusBar();
      const sk = ensureSessionKeyForWrite();
      void savePrefs(
        { session_key: sk, stage_bindings: { [stage]: isEmpty ? null : nextEntry } },
        { toastOnSuccess: t("stageBindingSavedToast") },
      );
      return;
    }
  }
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
  if (target.id === "sb-default-profile") {
    const nextProf = normalizeDefaultProfile(target.value);
    draftPrefs.default_profile = nextProf;
    if (nextProf !== "auto") sbInspectedProfileId = nextProf;
    renderDrawer();
    renderEffectiveStatusBar();
    const sk = ensureSessionKeyForWrite();
    void savePrefs({ session_key: sk, default_profile: nextProf }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (target instanceof HTMLSelectElement && target.dataset.profOvPid && target.dataset.profOvKey) {
    const pid = target.dataset.profOvPid.trim();
    const key = target.dataset.profOvKey.trim() as keyof ProfileModelOverrideEntry;
    const val = target.value.trim();
    const profObj = sidebarDomainProfiles.find((p) => p.id === pid);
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
    const patchEntry: Record<string, string> = { [key]: val };
    entry[key] = val;
    const effortPairMap: Partial<Record<keyof ProfileModelOverrideEntry, keyof ProfileModelOverrideEntry>> = {
      design_codex_model: "design_codex_effort",
      execute_codex_model: "execute_codex_effort",
      review_codex_model: "review_codex_effort",
    };
    const pairedEffKey = effortPairMap[key];
    if (pairedEffKey) {
      const sup = getSupportedEfforts(val);
      const curEff = entry[pairedEffKey] || defaultValMap[pairedEffKey];
      if (!sup.includes(curEff)) {
        const nextEff = sup[0] || "high";
        entry[pairedEffKey] = nextEff;
        patchEntry[pairedEffKey] = nextEff;
      }
    }
    nextMap[pid] = entry;
    draftPrefs.profile_model_overrides = nextMap;
    renderDrawer();
    const sk = ensureSessionKeyForWrite();
    void savePrefs(
      { session_key: sk, profile_model_overrides: { [pid]: patchEntry } },
      { toastOnSuccess: t("twoStageSavedToast", { name: profileShortLabel(pid, profObj) }) },
    );
    return;
  }
  if (activeDrawer === "model" || activeDrawer === "quota") {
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
    const nextAllow = !draftPrefs.reset_credit_policy.allow_model_auto_use;
    draftPrefs.reset_credit_policy.allow_model_auto_use = nextAllow;
    renderDrawer();
    void savePrefs(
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
  if (button.hasAttribute("data-sb-tibo-details")) {
    syncDraftFromDom();
    sbTiboDetailsOpen = !sbTiboDetailsOpen;
    renderDrawer();
    return;
  }
  if (button.hasAttribute("data-sb-tibo-toggle")) {
    syncDraftFromDom();
    const nextTibo = !(draftPrefs.tibo_monitor_enabled !== false);
    draftPrefs.tibo_monitor_enabled = nextTibo;
    renderDrawer();
    void savePrefs(
      { tibo_monitor_enabled: nextTibo },
      { accountOnly: true, toastOnSuccess: t("intelInstantSaved") },
    );
    return;
  }
  if (button.dataset.accToggle) {
    const k = button.dataset.accToggle as "model" | "exhausted" | "profiles" | "rules" | "pi";
    syncDraftFromDom();
    if (k === "model" || k === "exhausted" || k === "profiles" || k === "rules" || k === "pi") {
      sbAccOpen[k] = !sbAccOpen[k];
      renderDrawer();
      if (k === "pi" && sbAccOpen.pi && !sbPiAgentData && !sbPiAgentLoading) {
        void fetchSidebarPiAgentStatus();
      }
      if (k === "rules" && sbAccOpen.rules && !sbGlobalRulesData && !sbGlobalRulesLoading) {
        void fetchSidebarGlobalRules();
      }
    }
    return;
  }
  if (button.dataset.codexRuntimeAction === "open_accounts") {
    activeDrawer = "accounts";
    renderHeaderPills();
    renderDrawer();
    void fetchAccountPool();
    return;
  }
  if (button.dataset.codexRuntimeAction === "install") {
    void runSidebarCodexRuntimeAction("setup_codex");
    return;
  }
  if (button.dataset.codexRuntimeAction === "copy_install") {
    const cmd = sbPiAgentData?.codex_runtime?.install_command || "npm install -g @openai/codex";
    await copyWithFeedback(cmd, cmd, t("codexRtToastCopiedCmd"));
    return;
  }
  if (button.dataset.piAction) {
    const act = button.dataset.piAction as "setup_and_use" | "reinstall" | "sync_auth" | "remove_managed" | "refresh";
    if (act === "refresh") {
      void fetchSidebarPiAgentStatus();
      void fetchSidebarGlobalRules();
    } else {
      void runSidebarPiAgentAction(act);
    }
    return;
  }
  if (button.dataset.agentOpenCreator === "sidebar") {
    const caps = app.getHostCapabilities();
    const currentlyAttached = isAgentCreatorDraftActive(agentCreatorDraft, hostBoundSessionKey);
    if (caps?.updateModelContext) {
      const prevDraft = agentCreatorDraft;
      agentCreatorDraft = currentlyAttached ? null : { sessionKey: hostBoundSessionKey };
      const synced = await syncConversationContext(prefsData);
      if (synced) {
        if (activeDrawer === "model") renderDrawer();
        showToast(currentlyAttached ? t("agentCapsuleDetachedToast") : t("agentCapsuleAttachedToast"));
        return;
      }
      agentCreatorDraft = prevDraft;
      if (activeDrawer === "model") renderDrawer();
    }
    await copyWithFeedback("/codex-agent ", "/codex-agent", t("agentCapsuleCopiedSlashToast"));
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
      renderDrawer();
      renderEffectiveStatusBar();
      const sk = ensureSessionKeyForWrite();
      void savePrefs(
        { session_key: sk, stage_bindings: { [stage]: isEmpty ? null : nextEntry } },
        { toastOnSuccess: t("stageModelClearedToast") },
      );
    }
    return;
  }
  if (button.hasAttribute("data-stage-bindings-reset")) {
    draftPrefs.stage_bindings = {};
    renderDrawer();
    renderEffectiveStatusBar();
    const sk = ensureSessionKeyForWrite();
    void savePrefs(
      { session_key: sk, stage_bindings: {} },
      { toastOnSuccess: t("stageResetToast") },
    );
    return;
  }
  if (button.dataset.globalRulesAction) {
    const act = button.dataset.globalRulesAction as "apply" | "adopt_manual" | "remove" | "refresh";
    if (act === "refresh") {
      void fetchSidebarGlobalRules();
    } else if (act === "apply" || act === "adopt_manual" || act === "remove") {
      void runSidebarGlobalRulesAction(act);
    }
    return;
  }
  if (button.dataset.profOvReset) {
    const pid = button.dataset.profOvReset.trim();
    if (pid && !inFlightSessionSave) {
      const nextMap = { ...normalizeProfileModelOverrides(draftPrefs.profile_model_overrides) };
      delete nextMap[pid];
      draftPrefs.profile_model_overrides = nextMap;
      const profObj = sidebarDomainProfiles.find((p) => p.id === pid);
      renderDrawer();
      const sk = hostBoundSessionKey || generateSessionKey();
      void savePrefs(
        { session_key: sk, profile_model_overrides: { [pid]: null } },
        { toastOnSuccess: t("twoStageResetToast", { name: profileShortLabel(pid, profObj) }) },
      );
    }
    return;
  }
  if (button.dataset.profOpenCreator === "sidebar") {
    const caps = app.getHostCapabilities();
    const currentlyAttached = isProfileCreatorDraftActive(profileCreatorDraft, hostBoundSessionKey);
    if (caps?.updateModelContext) {
      const prevDraft = profileCreatorDraft;
      profileCreatorDraft = currentlyAttached ? null : { sessionKey: hostBoundSessionKey };
      const synced = await syncConversationContext(prefsData);
      if (synced) {
        if (activeDrawer === "model") renderDrawer();
        showToast(currentlyAttached ? t("profDetachedToast") : t("profAttachedToast"));
        return;
      }
      profileCreatorDraft = prevDraft;
      if (activeDrawer === "model") renderDrawer();
    }
    await copyWithFeedback("/codex-profile ", "/codex-profile", t("profCopiedSlashToast"));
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
          const prevHash = hotWin.__CODEX_SIDEBAR_HASH__;
          const pendingHotState: HotSidebarState = {
            app,
            hostContext: app.getHostContext(),
            sessionKey: currentSessionKey,
            hostBoundSessionKey,
            sessionBindingMode,
            autoCreatedTempKey,
            pendingConfigSync,
            profileCreatorDraft,
            agentCreatorDraft,
            pageBootMs,
            lastSeenActivationSeq,
            lastSeenSyncSeq,
            lastSeenInvocationSeq,
            activeDrawer,
            telemetryViewMode,
            hasUserToggledView,
            piAgentData: sbPiAgentData,
            globalRulesData: sbGlobalRulesData,
            reloaded: true,
            disposePrevious: cleanupSidebarLifecycle,
          };
          hotWin.__CODEX_SIDEBAR_HASH__ = assembled.buildHash;
          hotWin.__CODEX_SIDEBAR_HOT__ = pendingHotState;
          document.querySelectorAll('script[data-sb-hot="1"]').forEach((el) => el.remove());
          const script = document.createElement("script");
          script.type = "module";
          script.dataset.sbHot = "1";
          script.textContent = assembled.code;
          document.body.appendChild(script);
          // Wait briefly to verify the new module actually booted (strict CSP may block dynamic inline scripts).
          // Because disposePrevious runs inside the new bundle on boot, the current sidebar stays alive on failure.
          await new Promise<void>((resolve) => window.setTimeout(resolve, 350));
          if (hotWin.__CODEX_SIDEBAR_HOT__ !== pendingHotState) {
            return;
          }
          delete hotWin.__CODEX_SIDEBAR_HOT__;
          if (prevHash === undefined) delete hotWin.__CODEX_SIDEBAR_HASH__;
          else hotWin.__CODEX_SIDEBAR_HASH__ = prevHash;
          script.remove();
          uiReloadStatus = "unsupported";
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
      reloadTasks.push(fetchModels(false), fetchSidebarPiAgentStatus(), fetchSidebarGlobalRules());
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
  if (button.dataset.accPin === "sb" || button.dataset.accUnpin === "sb") {
    if (!currentSessionKey) return;
    if (autoCreatedTempKey === currentSessionKey) {
      autoCreatedTempKey = null;
    }
    const nextAccId = button.dataset.accPin === "sb" ? (button.dataset.accId || "").trim() : "";
    if (button.dataset.accPin === "sb" && !nextAccId) return;
    accountBusy = true;
    renderDrawer();
    try {
      const res = await app.callServerTool({
        name: MCP_TOOLS.APP_SET_PREFS,
        arguments: {
          session_key: currentSessionKey,
          codex_account_id: nextAccId || null,
        },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const updated = extractStructuredPayload<typeof DEFAULT_PREFS>(res);
        if (updated) {
          prefsData = normalizeSharedUserPrefs(updated, DEFAULT_PREFS, prefsData.routing_policy);
        } else {
          prefsData = { ...prefsData, codex_account_id: nextAccId || null };
        }
        const effectiveTarget = nextAccId || accountPoolData?.active_account_id || null;
        applyCommittedCodexAccountChange(effectiveTarget, accountPoolData);
        const targetEntry = nextAccId ? accountPoolData?.accounts?.find((a) => a.id === nextAccId) : null;
        const targetLabel = targetEntry?.email || targetEntry?.label || nextAccId;
        showToast(nextAccId ? t("accSessionPinnedToast", { label: targetLabel }) : t("accSessionUnpinnedToast"));
        await fetchAccountPool();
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
  if (button.dataset.accAutoSwitch === "sb") {
    const accId = button.dataset.accId;
    if (!accId || accountBusy) return;
    const curAcc = (accountPoolData?.accounts || []).find((a) => a.id === accId);
    const nextEnabled = curAcc?.auto_switch_enabled === false;
    accountBusy = true;
    renderDrawer();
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
    const reqSeq = ++tiboReqSeq;
    tiboDismissInFlight += 1;
    try {
      const res = await app.callServerTool({ name: MCP_TOOLS.CODEX_APP_TIBO_DISMISS, arguments: { post_id: postId } });
      const data = extractStructuredPayload<TiboMonitorPayload>(res);
      if (data && reqSeq === tiboReqSeq) tiboData = data;
      renderTiboAlertBanner();
      if (activeDrawer === "quota") renderDrawer();
    } catch {
      showToast(t("refreshFailed"));
    } finally {
      tiboDismissInFlight = Math.max(0, tiboDismissInFlight - 1);
      if (tiboDismissInFlight === 0 && !tiboChecking && tiboPendingRefresh) {
        const nextForce = tiboPendingForce;
        tiboPendingRefresh = false;
        tiboPendingForce = false;
        void fetchTiboStatus(nextForce);
      }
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
  if (button.id === "sb-update-apply") {
    void applySidebarPluginUpdate();
    return;
  }
  if (button.id === "sb-update-dismiss") {
    const key = resolveUpdateReminderKey(sidebarUpdateStatus);
    if (key) {
      const prevDismissed = sidebarDismissedUpdateKey;
      const prevPrefsDismissed = prefsData.dismissed_update_version || "";
      sidebarDismissedUpdateKey = key;
      prefsData.dismissed_update_version = key;
      draftPrefs.dismissed_update_version = key;
      renderSidebarUpdateBanner();
      const saved = await savePrefs(
        { dismissed_update_version: key },
        { dismissUpdateOnly: true, toastOnSuccess: t("updBannerDismissedToast") },
      );
      if (!saved && !lifecycleAbort.signal.aborted) {
        sidebarDismissedUpdateKey = prevDismissed;
        prefsData.dismissed_update_version = prevPrefsDismissed;
        draftPrefs.dismissed_update_version = prevPrefsDismissed;
        renderSidebarUpdateBanner();
      }
    } else {
      renderSidebarUpdateBanner();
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
      void fetchSidebarPiAgentStatus();
      void fetchSidebarGlobalRules();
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
  if (button.id === "sb-codex-toggle" || button.id === "sb-quick-enable-codex") {
    if (inFlightSessionSave) return;
    autoEnableOnOpenAttempted = true;
    userManuallyToggledCodex = true;
    const quotaUnavailable = isSidebarCodexQuotaUnavailable();
    const nextEnabled = button.id === "sb-quick-enable-codex" ? true : prefsData.codex_enabled !== true;
    if (quotaUnavailable && nextEnabled) {
      showToast(t("sbCodexQuotaUnavailableToast"), true);
      activeDrawer = "accounts";
      renderHeaderPills();
      renderDrawer();
      void fetchSidebarGlobalRules();
      return;
    }
    const sessionKey = ensureSessionKeyForWrite();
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
    draftPrefs.collaboration_intensity = prefsData.collaboration_intensity;
    draftPrefs.default_autonomy = prefsData.default_autonomy;
    draftPrefs.quota_elasticity = structuredClone(prefsData.quota_elasticity);
    draftPrefs.profile_model_overrides = structuredClone(prefsData.profile_model_overrides);
    draftPrefs.quota_exhausted_behavior = prefsData.quota_exhausted_behavior;
    draftPrefs.handback_wrapup_owner = prefsData.handback_wrapup_owner;
    draftPrefs.codex_wrapup_reserve_percent = prefsData.codex_wrapup_reserve_percent;
    draftPrefs.mode = prefsData.mode;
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
  if (button.dataset.setIntensity) {
    syncDraftFromDom();
    const nextIntensity = normalizeCollaborationIntensity(button.dataset.setIntensity);
    draftPrefs.collaboration_intensity = nextIntensity;
    renderDrawer();
    renderEffectiveStatusBar();
    const sk = ensureSessionKeyForWrite();
    void savePrefs({ session_key: sk, collaboration_intensity: nextIntensity }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.dataset.setEngine) {
    syncDraftFromDom();
    const nextEngine = normalizeExecutionEngine(button.dataset.setEngine);
    if (nextEngine === "pi" && !sbPiAgentData?.ready) {
      sbAccOpen.pi = true;
      renderDrawer();
      if (!sbPiAgentData && !sbPiAgentLoading) void fetchSidebarPiAgentStatus();
      showToast(t("piToastNotReady"));
      return;
    }
    const targetEng = sbEnginesData.find((e) => e.id === nextEngine);
    const prevEngine = normalizeExecutionEngine(draftPrefs.execution_engine);
    draftPrefs.execution_engine = nextEngine;
    if (nextEngine !== "codex" && nextEngine !== "pi" && targetEng && !targetEng.ready) {
      sbAccOpen.pi = true;
      renderDrawer();
      showToast(t("engToastNotReady", { name: engineDisplayLabel(nextEngine, sbEnginesData) }));
      return;
    }
    const sk = ensureSessionKeyForWrite();
    const patch: Record<string, unknown> = { session_key: sk, execution_engine: nextEngine };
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
    renderDrawer();
    renderEffectiveStatusBar();
    void savePrefs(
      patch,
      { toastOnSuccess: t("engToastSwitched", { name: engineDisplayLabel(nextEngine, sbEnginesData) }) },
    );
    return;
  }
  if (button.dataset.setAutonomy) {
    syncDraftFromDom();
    const nextAutonomy = normalizeAutonomyLevel(button.dataset.setAutonomy);
    draftPrefs.default_autonomy = nextAutonomy;
    renderDrawer();
    const sk = ensureSessionKeyForWrite();
    void savePrefs({ session_key: sk, default_autonomy: nextAutonomy }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.hasAttribute("data-set-elastic-toggle")) {
    syncDraftFromDom();
    const cur = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    const nextEnabled = !cur.enabled;
    draftPrefs.quota_elasticity = normalizeQuotaElasticity({ enabled: nextEnabled, mode: cur.mode });
    renderDrawer();
    const sk = ensureSessionKeyForWrite();
    void savePrefs({ session_key: sk, quota_elasticity: { enabled: nextEnabled } }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.dataset.setElastic) {
    syncDraftFromDom();
    const cur = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    const nextEl = normalizeQuotaElasticity({ enabled: cur.enabled, mode: button.dataset.setElastic });
    draftPrefs.quota_elasticity = nextEl;
    renderDrawer();
    const sk = ensureSessionKeyForWrite();
    void savePrefs({ session_key: sk, quota_elasticity: { mode: nextEl.mode } }, { toastOnSuccess: t("intelInstantSaved") });
    return;
  }
  if (button.dataset.setExhausted) {
    syncDraftFromDom();
    const nextEx = normalizeExhaustedBehavior(button.dataset.setExhausted);
    draftPrefs.quota_exhausted_behavior = nextEx;
    renderDrawer();
    const sk = ensureSessionKeyForWrite();
    void savePrefs({ session_key: sk, quota_exhausted_behavior: nextEx }, { toastOnSuccess: t("intelInstantSaved") });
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
    const binding = getEffectiveCodexBinding();
    const expectedAccId =
      binding.mode === "pinned"
        ? binding.effectiveAccountId || binding.pinnedAccountId || null
        : binding.effectiveAccountId || currentActiveCodexAccountId();
    const quotaAccId =
      typeof quotaData?.account_id === "string" && quotaData.account_id.trim()
        ? quotaData.account_id.trim()
        : null;
    if (binding.mode === "pinned" && expectedAccId && quotaAccId && quotaAccId !== expectedAccId) {
      showToast(t("quotaUnavailable"), true);
      return;
    }
    const resolvedAccId = expectedAccId || quotaAccId;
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
    const collaborationIntensity = normalizeCollaborationIntensity(draftPrefs.collaboration_intensity);
    const defaultAutonomy = normalizeAutonomyLevel(draftPrefs.default_autonomy);
    const quotaElasticity = normalizeQuotaElasticity(draftPrefs.quota_elasticity);
    const exhaustedBehavior = normalizeExhaustedBehavior(draftPrefs.quota_exhausted_behavior);
    const wrapupOwner = normalizeWrapupOwner(draftPrefs.handback_wrapup_owner);
    const wrapupReserve = normalizeWrapupReservePct(draftPrefs.codex_wrapup_reserve_percent);
    await savePrefs({
      session_key: sessionKey,
      codex_enabled: effectiveEnabled,
      default_profile: defaultProfile,
      collaboration_intensity: collaborationIntensity,
      default_autonomy: defaultAutonomy,
      quota_elasticity: quotaElasticity,
      quota_exhausted_behavior: exhaustedBehavior,
      handback_wrapup_owner: wrapupOwner,
      codex_wrapup_reserve_percent: wrapupReserve,
      mode: "auto",
    });
    return;
  }
  if (button.id === "sb-copy-thread" && currentThreadId) {
    await copyWithFeedback(currentThreadId, "Thread ID");
    flashCopyButton(button);
    return;
  }
  if (button.id === "sb-copy-result" && currentSummaryText) {
    await copyWithFeedback(currentSummaryText, t("sbResultTitle"));
    flashCopyButton(button);
    return;
  }
  if (button.id === "sb-result-toggle" && displayedRecord) {
    expandedResultCallId = expandedResultCallId === displayedRecord.call_id ? "" : displayedRecord.call_id;
    const bodyEl = document.getElementById("sb-result-body");
    if (bodyEl) {
      const expanded = expandedResultCallId === displayedRecord.call_id;
      bodyEl.classList.toggle("is-collapsed", !expanded);
      button.textContent = expanded ? t("sbCollapseShort") : t("sbExpandAll");
    }
    return;
  }
  if (button.dataset.turnCall) {
    selectedTurnCallId = button.dataset.turnCall;
    const allRecs = [...(snapshot?.active_calls || []), ...(snapshot?.history || [])];
    pinnedTurnRecord = allRecs.find((r) => r.call_id === selectedTurnCallId) || pinnedTurnRecord;
    hideStepTip();
    renderState(true);
    return;
  }
  if (button.dataset.returnLive) {
    selectedTurnCallId = null;
    pinnedTurnRecord = null;
    hideStepTip();
    renderState(true);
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
    selectedTurnCallId = null;
    pinnedTurnRecord = null;
    saveSessionStorageKey("codex_mcp_dismissed_record_id", dismissedRecordId);
    renderState(true);
    return;
  }
  if (button.dataset.togglePlanExpand) {
    const cid = button.dataset.togglePlanExpand;
    if (expandedPlanCallIds.has(cid)) expandedPlanCallIds.delete(cid);
    else expandedPlanCallIds.add(cid);
    renderState(true);
    return;
  }
  if (button.dataset.toggleStepsExpand) {
    const cid = button.dataset.toggleStepsExpand;
    if (expandedStepsCallIds.has(cid)) expandedStepsCallIds.delete(cid);
    else expandedStepsCallIds.add(cid);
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
  if (prefsLoaded || profileCreatorDraft || agentCreatorDraft) {
    void syncConversationContext(prefsData);
  }
});

lifecycleTimers.push(
  window.setInterval(() => {
    if (document.hidden || liveStartMono === null || !liveCallId) return;
    const elapsed = formatDuration(performance.now() - liveStartMono);
    const titleEl = document.getElementById("sb-title");
    if (titleEl) titleEl.textContent = phaseTitle(livePhase, elapsed);
    const clockEl = document.getElementById("sb-elapsed");
    if (clockEl) clockEl.textContent = elapsed;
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

window.addEventListener("blur", () => {
  sbWindowFocused = false;
  scheduleSidebarTelemetryPoll();
}, { signal: lifecycleAbort.signal });

window.addEventListener("focus", () => {
  sbWindowFocused = true;
  if (!document.hidden) {
    if (hasAppliedDefaultView || prefsLoaded) {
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

async function adoptTempOverrideOntoPermanent(tempKey: string, permanentKey: string): Promise<boolean> {
  if (lifecycleAbort.signal.aborted) return false;
  const seq = ++prefsReqSeq;
  const gen = bindingGeneration;
  try {
    const res = await app.callServerTool({
      name: MCP_TOOLS.APP_ADOPT_SESSION,
      arguments: { session_key: permanentKey, adopt_session_key: tempKey },
    });
    if (lifecycleAbort.signal.aborted) return false;
    if (seq !== prefsReqSeq || gen !== bindingGeneration) return false;
    if (hostBoundSessionKey && !hostBoundSessionKey.startsWith("conv-") && hostBoundSessionKey !== permanentKey) {
      return false;
    }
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
              execution_engine: "codex",
              stage_bindings_key: "",
              default_profile: "auto",
              collaboration_intensity: "standard",
              default_autonomy: "checkpoint",
              quota_elasticity_key: "off:balanced",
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
      return true;
    }
    pendingTempAdoptionByKey.set(permanentKey, tempKey);
    return false;
  } catch {
    pendingTempAdoptionByKey.set(permanentKey, tempKey);
    return false;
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
      Boolean(prefsData.has_session_override || inFlightSessionSave?.targetKey === currentSessionKey)
        ? currentSessionKey
        : null;
    const isSyntheticAutoTemp = Boolean(prevLiveTempKey && prevLiveTempKey === autoCreatedTempKey);
    const keyChanged = commitSessionKey(rawKey, "explicit", { isHostConfirmed: true });
    if (prevLiveTempKey) {
      if (isSyntheticAutoTemp) {
        discardSyntheticAutoTempKey(prevLiveTempKey);
      } else {
        pendingTempAdoptionByKey.set(rawKey, prevLiveTempKey);
        if (pendingTempAdoptionByKey.size > 16) {
          const oldestKey = pendingTempAdoptionByKey.keys().next().value;
          if (oldestKey) pendingTempAdoptionByKey.delete(oldestKey);
        }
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
    const clearedDraft = Boolean(profileCreatorDraft || agentCreatorDraft);
    if (clearedDraft) {
      profileCreatorDraft = null;
      agentCreatorDraft = null;
      if (activeDrawer === "model") renderDrawer();
    }
    if (keyChanged || args?.enable_codex === true) {
      bumpBindingGeneration(telemetryViewMode === "session");
      renderState(true);
      scheduleSidebarTelemetryPoll(true);
    }
    if ((prefsLoaded && clearedPending) || clearedDraft) {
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
  autoEnableOnOpenAttempted = true;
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
      telemetryInFlightKey = null;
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
    prevKey && prevKey.startsWith("conv-") && prevHadOverride && prevKey !== autoCreatedTempKey
      ? prevKey
      : stashedTempKey && stashedTempKey.startsWith("conv-") && stashedTempKey !== autoCreatedTempKey
        ? stashedTempKey
        : null;
  if (prevKey && prevKey === autoCreatedTempKey && incomingKey && incomingKey !== prevKey) {
    discardSyntheticAutoTempKey(prevKey);
  }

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
      telemetryInFlightKey = null;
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

  // Self-heal adoption: if an EXPLICIT permanent conversation key arrives while this sidebar holds a
  // pending temporary `conv-*` override created in this chat, merge it atomically onto the permanent key
  // (even if the permanent key previously existed, e.g., with codex_enabled=false) so the user's explicit
  // latest toggle always takes effect! Never adopt onto an auto-restored session or conflicting host chat.
  if (
    incomingBindingMode === "explicit" &&
    incomingKey &&
    !incomingKey.startsWith("conv-") &&
    !data.codex_activated &&
    incomingKey !== suppressTempReplayForKey &&
    (!hostContextSessionKey || hostContextSessionKey === incomingKey) &&
    candidateTempKey &&
    candidateTempKey !== incomingKey &&
    data.prefs
  ) {
    if (inFlightSessionSave && inFlightSessionSave.targetKey === candidateTempKey) {
      pendingTempAdoptTargetByTempKey.set(candidateTempKey, { permanentKey: incomingKey, gen: bindingGeneration });
      renderState(true);
      if (shouldRepollAll) {
        void fetchTelemetry();
      } else if (telemetryViewMode === "all" || currentSessionKey) {
        scheduleSidebarTelemetryPoll();
      }
      return;
    }
    if (!inFlightSessionSave) {
      void adoptTempOverrideOntoPermanent(candidateTempKey, incomingKey);
      renderState(true);
      if (shouldRepollAll) {
        void fetchTelemetry();
      } else if (telemetryViewMode === "all" || currentSessionKey) {
        scheduleSidebarTelemetryPoll();
      }
      return;
    }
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
  const prevTemp =
    hostBoundSessionKey && hostBoundSessionKey.startsWith("conv-")
      ? hostBoundSessionKey
      : currentSessionKey && currentSessionKey.startsWith("conv-")
        ? currentSessionKey
        : null;
  const prevTempIsSyntheticAuto = Boolean(prevTemp && prevTemp === autoCreatedTempKey);
  const prevTempHasWork = Boolean(
    prevTemp &&
      !prevTempIsSyntheticAuto &&
      (prefsData.has_session_override || inFlightSessionSave?.targetKey === prevTemp),
  );
  hostContextSessionKey = hostKey;
  if (!commitSessionKey(hostKey, "explicit", { isHostConfirmed: true })) return;
  bumpBindingGeneration(telemetryViewMode === "session");
  if (prevTempIsSyntheticAuto && prevTemp && !hostKey.startsWith("conv-")) {
    discardSyntheticAutoTempKey(prevTemp);
    // Allow auto-enable policy to re-evaluate cleanly against the newly bound permanent session's real overrides.
    autoEnableOnOpenAttempted = false;
  }
  if (prevTemp && prevTempHasWork && !hostKey.startsWith("conv-")) {
    if (inFlightSessionSave?.targetKey === prevTemp) {
      pendingTempAdoptTargetByTempKey.set(prevTemp, { permanentKey: hostKey, gen: bindingGeneration });
      if (!deferFetch && (hasAppliedDefaultView || prefsLoaded)) {
        void fetchTelemetry();
        refreshQuotaDecisionsScoped(true);
      }
      renderState(true);
      return;
    }
    if (!deferFetch) {
      void adoptTempOverrideOntoPermanent(prevTemp, hostKey);
      if (hasAppliedDefaultView || prefsLoaded) {
        void fetchTelemetry();
        refreshQuotaDecisionsScoped(true);
      }
      renderState(true);
      return;
    }
    pendingTempAdoptionByKey.set(hostKey, prevTemp);
  }
  if (deferFetch) return;
  void fetchPrefs(false).then(() => {
    if (lifecycleAbort.signal.aborted) return;
    if (!bootAutoEnablePending && !autoEnableOnOpenAttempted) {
      maybeAutoEnableCodexOnOpen();
    }
  });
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
void Promise.allSettled([fetchPrefs(), fetchQuota(false), fetchAccountPool()]).then(() => {
  if (lifecycleAbort.signal.aborted) return;
  const didAutoEnable = maybeAutoEnableCodexOnOpen();
  bootAutoEnablePending = false;
  void fetchSidebarProfiles();
  void fetchSidebarPiAgentStatus();
  void fetchSidebarGlobalRules();
  if ((hasAppliedDefaultView || prefsLoaded) && !snapshot) {
    void fetchTelemetry(true);
  }
  if (!didAutoEnable && prefsLoaded) {
    void syncConversationContext(prefsData);
  }
  refreshQuotaDecisionsScoped(true);
  if (prefsLoaded && !prefsLoadFailed && prefsData.tibo_monitor_enabled !== false) {
    void fetchTiboStatus(false);
  }
  if (prefsLoaded && !prefsLoadFailed && !prefsLastFetchFailed && prefsData.auto_check_update !== false) {
    void checkSidebarPluginUpdate();
  }
});
if (hotState?.reloaded) {
  showToast(t("sbReloadedToast"));
}
