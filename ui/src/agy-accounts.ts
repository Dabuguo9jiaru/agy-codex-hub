import type { App } from "@modelcontextprotocol/ext-apps";
import { getLang, t } from "./i18n.js";
import { ICONS } from "./icons.js";
import { MCP_TOOLS } from "./tool-names.js";
import {
  confirmDialog,
  copyWithFeedback,
  escapeHtml,
  extractStructuredPayload,
  formatAccountDisplayName,
  formatClockTime,
  formatCompactMonthDayTime,
  formatRelativeAge,
  openExternalLink,
  renderExternalSchedulesBanner,
  resolveRankPillTone,
  showToast,
  type ExternalSchedulesSummary,
} from "./shared.js";

export type AgyActiveSource =
  | "host_live"
  | "os_credential"
  | "desktop_db"
  | "cli"
  | "store_cached"
  | "none";

export type AgySwitchBlockReason =
  | "already_active"
  | "suspended"
  | "auth_invalid"
  | "missing_refresh_token"
  | null;

export interface AgyQuotaWindow {
  remainingPct: number | null;
  resetAtMs: number | null;
  isResetPassed: boolean;
  projectedNextResetAtMs?: number | null;
  lastPassedResetAtMs?: number | null;
  cyclesAdvanced?: number;
  isProjected?: boolean;
  needsCalibration?: boolean;
}

export interface AgyQuotaPool {
  poolKey: string;
  label: string;
  fiveHour: AgyQuotaWindow | null;
  weekly: AgyQuotaWindow | null;
}

export type AgySwitchGroup =
  | "active"
  | "ready"
  | "assumed_reset"
  | "low_weekly_warning"
  | "tail_fallback"
  | "five_hour_limited"
  | "weekly_exhausted"
  | "manual_only"
  | "unavailable";

export interface AgyDirectRefreshPolicy {
  eligible: boolean;
  reason: string;
  nextEligibleAtMs?: number | null;
}

export interface AgyAccountItem {
  accountId: string;
  email: string;
  name: string | null;
  tierLabel: string | null;
  isActive: boolean;
  switchable: boolean;
  switchBlockReason: AgySwitchBlockReason;
  quotaUpdatedAtMs: number | null;
  mobileReady?: boolean;
  autoSwitchEnabled?: boolean;
  remoteSupported?: boolean;
  pools: AgyQuotaPool[];
  switchRank?: number;
  switchGroup?: AgySwitchGroup;
  directRefreshPolicy?: AgyDirectRefreshPolicy | null;
}

export type AgyRemoteClientMode = "desktop_only" | "web" | "mobile_app";

export type AgySwitchMode = "service_reload" | "full_restart";

export interface AgySwitchState {
  status: "idle" | "restart_pending" | "verified" | "failed";
  targetEmail: string | null;
  rollback: "not_needed" | "reported_restored" | "unconfirmed";
  messageCode: string | null;
  switchMode?: AgySwitchMode | null;
  fallbackReason?: string | null;
}

export type AgyAutoSwitchStatus =
  | "disabled"
  | "watching"
  | "blocked_no_candidates"
  | "cooldown"
  | "switching"
  | "waiting_idle"
  | "error";

export type AgySelectionReason =
  | "earliest_weekly_reset"
  | "earliest_five_hour_reset"
  | "highest_weekly_balance"
  | "highest_five_hour_balance"
  | "only_candidate";

export interface AgyAutoSwitchCandidate {
  accountId: string;
  email: string;
  weeklyResetAtMs: number | null;
  fiveHourResetAtMs: number | null;
  selectionReason: AgySelectionReason;
}

export interface AgyAutoSwitchFallbackCandidate extends AgyAutoSwitchCandidate {
  weeklyRemainingPct: number;
}

export interface AgyAutoSwitchUpcomingReset {
  accountId: string;
  email: string;
  weeklyResetAtMs: number;
}

export interface AgyAutoSwitchLastEvent {
  trigger: "quota_blocked" | "low_quota_buffer" | "proactive_earliest_reset";
  atMs: number;
  targetEmail: string | null;
  outcome: "restart_scheduled" | "verified" | "blocked" | "failed";
  reasonCode: string | null;
}

export type AgyAutoResumeMode = "notify_in_place" | "structured_handoff" | "off";

export interface AgyAutoResumeRecord {
  status: "dispatched" | "notified" | "skipped" | "failed" | "expired" | "cancelled";
  sourceConversationId: string | null;
  resumedConversationId: string | null;
  targetEmail: string | null;
  atMs: number;
  reason: string | null;
}

export interface AgyAutoSwitchState {
  enabled: boolean;
  proactiveEarliestReset: boolean;
  autoResumeMode?: AgyAutoResumeMode;
  autoResumeAfterSwitch?: boolean;
  lowQuotaThresholdPct?: number;
  status: AgyAutoSwitchStatus;
  reasonCode: string | null;
  cooldownUntilMs: number | null;
  nextCandidate: AgyAutoSwitchCandidate | null;
  fallbackCandidate?: AgyAutoSwitchFallbackCandidate | null;
  upcomingReset?: AgyAutoSwitchUpcomingReset | null;
  lastEvent: AgyAutoSwitchLastEvent | null;
  lastAutoResume?: AgyAutoResumeRecord | null;
}

export interface AgyOffloadAdvice {
  status: "healthy" | "low_no_standby" | "exhausted_no_standby" | "standby_available" | "unknown";
  geminiFiveHourPct: number | null;
  geminiWeeklyPct: number | null;
  hasEligibleStandby: boolean;
  secondaryPoolUsable: boolean;
  recommendedStrategy: "codex_first" | null;
  thresholdPct?: number | null;
  limitingPool?: "gemini" | "secondary" | null;
  limitingWindow?: "5h" | "weekly" | null;
  resetsAtMs?: number | null;
  resetsAtIso?: string | null;
  secondsUntilReset?: number | null;
  resumeWaitSec?: number | null;
  secondaryFiveHourPct?: number | null;
  secondaryWeeklyPct?: number | null;
}

export interface AgyWarmupRunEntry {
  date?: string;
  slot: string;
  status: "ok" | "deferred" | "skipped" | "desktop_offline" | "error" | "in_progress" | string;
  account_email?: string | null;
  duration_ms?: number;
  ran_at?: number | null;
  manual?: boolean;
  deferred_from?: string | null;
  resets_at?: number | null;
  deferred_until?: number | null;
  reason?: string | null;
  error?: string | null;
}

export interface AgyWarmupPendingPostReset {
  date?: string;
  source_slot: string;
  account_email?: string | null;
  resets_at?: number | null;
  run_at: number;
  target_hhmm: string;
  status?: string;
}

export interface AgyWarmupStatus {
  config: {
    enabled: boolean;
    times: string[];
  };
  running: boolean;
  today?: string;
  next_slot?: string | null;
  os_sync?: {
    ok: boolean;
    mode: string;
    synced_at?: number | null;
    tasks?: string[];
    error?: string | null;
  } | null;
  last_run?: AgyWarmupRunEntry | null;
  pending_post_reset?: AgyWarmupPendingPostReset | null;
  external_schedules?: ExternalSchedulesSummary | null;
}

export interface AgyOverviewPayload {
  schemaVersion: 1;
  engineMode?: "native";
  available: boolean;
  unavailableReason: string | null;
  viewerAvailable: boolean;
  viewerError: string | null;
  viewerVersion?: string | null;
  directBackupQueryEnabled: boolean;
  seamlessReloadEnabled?: boolean;
  remoteClientMode?: AgyRemoteClientMode;
  mobileRemoteGuardEnabled?: boolean;
  remotePreferFullRestart?: boolean;
  codexBusy?: boolean;
  active: {
    email: string | null;
    source: AgyActiveSource;
  };
  accounts: AgyAccountItem[];
  switchState: AgySwitchState;
  autoSwitch?: AgyAutoSwitchState;
  warmup?: AgyWarmupStatus | null;
  offloadAdvice?: AgyOffloadAdvice | null;
}

export interface AgyRefreshPayload {
  schemaVersion: 1;
  accountId: string;
  status: "updated" | "unchanged" | "blocked" | "backoff" | "skipped" | "failed";
  reason: string | null;
  retryAtMs: number | null;
  account: AgyAccountItem | null;
}

export interface AgySwitchPayload {
  schemaVersion: 1;
  status: "restart_scheduled" | "already_active" | "confirmation_required" | "blocked" | "failed";
  reason: string | null;
  targetEmail: string | null;
  handoffUrl: string | null;
  confirmationId: string | null;
  rollback: "not_needed" | "reported_restored" | "unconfirmed";
  switchMode?: AgySwitchMode | null;
  fallbackReason?: string | null;
}

export interface AgyRemovePayload {
  schemaVersion: 1;
  status: "removed" | "blocked" | "failed";
  reason: string | null;
  removedEmail: string | null;
}

export interface AgySetAutoSwitchPayload {
  schemaVersion: 1;
  autoSwitch: AgyAutoSwitchState;
  autoResumeMode?: AgyAutoResumeMode;
  autoResumeAfterSwitch?: boolean;
  directBackupQueryEnabled?: boolean;
  seamlessReloadEnabled?: boolean;
  remoteClientMode?: AgyRemoteClientMode;
  mobileRemoteGuardEnabled?: boolean;
  remotePreferFullRestart?: boolean;
  updatedAccountMobileReady?: {
    accountId: string;
    email: string;
    mobileReady: boolean;
  } | null;
  updatedAccountAutoSwitch?: {
    accountId: string;
    email: string;
    autoSwitchEnabled: boolean;
  } | null;
}

export interface AgyOAuthLoginPayload {
  schemaVersion: 1;
  status: "idle" | "pending" | "completed" | "failed" | "cancelled" | "expired";
  reason: string | null;
  authUrl: string | null;
  email: string | null;
  existed: boolean;
  expiresAtMs: number | null;
}

export const AGY_ACCOUNTS_CSS = `
.agy-root { display: grid; gap: 10px; min-width: 0; }
.agy-root > * { min-width: 0; }
.agy-head {
  display: flex; align-items: center; justify-content: space-between;
  flex-wrap: wrap; gap: 8px;
}
.agy-head-left { display: grid; gap: 2px; min-width: 0; }
.agy-head-title-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.agy-head-title { font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.agy-head-sub { font-size: var(--fg-fs-xs); color: var(--fg-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.agy-iso-hint {
  font-size: var(--fg-fs-xs); color: var(--fg-subtle); line-height: 1.45;
  padding: 6px 9px; border-radius: var(--fg-radius-sm);
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.agy-banner {
  display: grid; gap: 6px; padding: 10px 12px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  font-size: var(--fg-fs-sm); line-height: 1.45; color: var(--fg-text);
}
.agy-banner.is-info {
  border-color: color-mix(in srgb, var(--fg-accent) 42%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 9%, var(--fg-surface));
}
.agy-banner.is-ok {
  border-color: color-mix(in srgb, var(--fg-ok) 42%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 9%, var(--fg-surface));
}
.agy-banner.is-warn {
  border-color: color-mix(in srgb, var(--fg-warn) 48%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
}
.agy-banner.is-err {
  border-color: color-mix(in srgb, var(--fg-err) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 10%, var(--fg-surface));
}
.agy-banner-title { font-weight: var(--fg-w-semibold); }
.agy-banner-desc { font-size: var(--fg-fs-xs); color: var(--fg-muted); }
.agy-banner-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: 2px; }
.agy-auto-card {
  display: grid; gap: 6px; padding: 9px 11px;
  border: 1px solid var(--fg-border); border-radius: var(--fg-radius-sm);
  background: var(--fg-surface-2);
}
.agy-auto-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: nowrap; }
.agy-auto-head-left { display: inline-flex; align-items: center; gap: 6px; min-width: 0; flex-wrap: wrap; }
.agy-auto-head-right { display: inline-flex; align-items: center; gap: 6px; flex: none; }
.agy-auto-title { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text); display: inline-flex; align-items: center; gap: 5px; }
.agy-auto-summary {
  display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
  padding-top: 4px; border-top: 1px solid color-mix(in srgb, var(--fg-border) 75%, transparent);
}
.agy-auto-chips { display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; min-width: 0; }
.agy-adv-btn {
  display: inline-flex; align-items: center; gap: 3px; flex: none;
  height: 22px; padding: 0 8px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: 11px; font-weight: var(--fg-w-medium);
  cursor: pointer; transition: border-color 140ms ease, color 140ms ease, background 140ms ease;
}
.agy-adv-btn:hover { border-color: var(--fg-border-strong); color: var(--fg-text); }
.agy-adv-btn.is-open {
  color: var(--fg-accent);
  border-color: color-mix(in srgb, var(--fg-accent) 42%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 9%, var(--fg-surface));
}
.agy-adv-panel {
  display: grid; gap: 4px; padding-top: 6px;
  border-top: 1px solid var(--fg-border);
}
.agy-toggle-row {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 6px 0; border-top: 1px solid var(--fg-border);
}
.agy-toggle-row.is-disabled { opacity: 0.62; }
.agy-toggle-row:first-of-type { border-top: 0; padding-top: 2px; }
.agy-adv-panel .agy-toggle-row:first-child { border-top: 0; padding-top: 2px; }
.agy-toggle-text { display: grid; gap: 2px; min-width: 0; }
.agy-toggle-label-row { display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.agy-toggle-label { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); color: var(--fg-text); }
.agy-toggle-desc { font-size: var(--fg-fs-xs); color: var(--fg-muted); line-height: 1.4; }
.agy-exhausted-row {
  display: grid; gap: 6px; padding: 7px 0 2px;
  border-top: 1px solid var(--fg-border);
}
.agy-toggle-head-inline {
  display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
}
.agy-seg {
  display: grid; grid-template-columns: 1fr 1fr; gap: 3px; padding: 2px;
  border-radius: 8px; background: var(--fg-surface); border: 1px solid var(--fg-border);
}
.agy-seg.is-3col { grid-template-columns: 1fr 1fr 1fr; }
.agy-mobile-tag {
  display: inline-flex; align-items: center; gap: 3px;
  height: 19px; padding: 0 7px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: 10.5px; font-weight: var(--fg-w-medium);
  cursor: pointer; transition: border-color 140ms ease, color 140ms ease, background 140ms ease;
}
.agy-mobile-tag:hover { border-color: var(--fg-border-strong); color: var(--fg-text); }
.agy-mobile-tag.is-on {
  color: var(--fg-accent);
  border-color: color-mix(in srgb, var(--fg-accent) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface));
}
.agy-mobile-tag:disabled { opacity: 0.55; cursor: not-allowed; }
.agy-queue-tag {
  display: inline-flex; align-items: center; gap: 3px;
  height: 19px; padding: 0 7px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: 10.5px; font-weight: var(--fg-w-medium);
  cursor: pointer; transition: border-color 140ms ease, color 140ms ease, background 140ms ease;
}
.agy-queue-tag:hover { border-color: var(--fg-border-strong); color: var(--fg-text); }
.agy-queue-tag.is-on {
  color: var(--fg-accent);
  border-color: color-mix(in srgb, var(--fg-accent) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface));
}
.agy-queue-tag.is-manual {
  color: var(--fg-warn);
  border-color: color-mix(in srgb, var(--fg-warn) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
}
.agy-queue-tag:disabled { opacity: 0.55; cursor: not-allowed; }
.agy-seg-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 4px;
  border: 1px solid transparent; border-radius: 6px; padding: 4px 8px;
  font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  background: transparent; color: var(--fg-muted); cursor: pointer; white-space: nowrap;
  transition: background 140ms ease, color 140ms ease, border-color 140ms ease;
}
.agy-seg-btn:hover:not(.is-active):not(:disabled) { color: var(--fg-text); background: var(--fg-surface-2); }
.agy-seg-btn.is-active {
  background: color-mix(in srgb, var(--fg-accent) 13%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 44%, transparent);
  color: var(--fg-accent); font-weight: var(--fg-w-semibold);
}
.agy-seg-btn:disabled { opacity: 0.6; cursor: wait; }
.agy-inline-warn {
  display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
  padding: 5px 8px; border-radius: 7px; font-size: var(--fg-fs-xs); color: var(--fg-warn);
  border: 1px solid color-mix(in srgb, var(--fg-warn) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 9%, var(--fg-surface));
}
.agy-mini-btn { height: 22px; padding: 0 8px; font-size: 11px; }
.agy-meta-foot { font-size: 11px; color: var(--fg-subtle); padding-top: 2px; }
.agy-switch {
  position: relative; flex: none; width: 38px; height: 22px; border-radius: 999px;
  border: 1px solid var(--fg-border-strong);
  background: color-mix(in srgb, var(--fg-muted) 26%, var(--fg-surface));
  cursor: pointer; padding: 0; transition: background 150ms ease, border-color 150ms ease;
}
.agy-switch[aria-checked="true"] {
  background: var(--fg-accent); border-color: var(--fg-accent);
}
.agy-switch:disabled { opacity: 0.55; cursor: not-allowed; }
.agy-switch-thumb {
  position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%;
  background: #ffffff; box-shadow: 0 1px 2px rgba(0, 0, 0, 0.25);
  transition: transform 150ms ease;
}
.agy-switch[aria-checked="true"] .agy-switch-thumb { transform: translateX(16px); }
.agy-buffer-controls { display: inline-flex; align-items: center; gap: 5px; flex: none; }
.agy-buffer-input {
  width: 54px; height: 25px; padding: 0 6px; border-radius: 7px; text-align: center;
  border: 1px solid var(--fg-border); background: var(--fg-surface); color: var(--fg-text);
  font-size: var(--fg-fs-xs); font-family: var(--fg-mono);
}
.agy-buffer-input:focus { outline: none; border-color: var(--fg-accent); }
.agy-buffer-unit { font-size: var(--fg-fs-xs); color: var(--fg-muted); }
.agy-buffer-save { height: 25px; padding: 0 8px; font-size: var(--fg-fs-xs); }
.agy-auto-meta { font-size: var(--fg-fs-xs); color: var(--fg-muted); display: grid; gap: 3px; }
.agy-grid {
  display: grid; gap: 10px; grid-template-columns: minmax(0, 1fr);
}
.agy-root.is-wide .agy-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
@media (max-width: 720px) {
  .agy-root.is-wide .agy-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
.agy-card {
  display: grid; gap: 8px; padding: 11px 12px; min-width: 0;
  border: 1px solid var(--fg-border); border-radius: var(--fg-radius-sm);
  background: var(--fg-surface);
}
.agy-card.is-active {
  border-color: color-mix(in srgb, var(--fg-ok) 48%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 4%, var(--fg-surface));
}
.agy-card-head { display: flex; align-items: center; gap: 9px; min-width: 0; }
.agy-avatar {
  width: 30px; height: 30px; border-radius: 50%; flex: none;
  display: grid; place-items: center; font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold);
  color: #ffffff; background: var(--fg-accent);
}
.agy-card.is-active .agy-avatar { background: var(--fg-ok); }
.agy-card-ident { flex: 1; min-width: 0; display: grid; gap: 2px; }
.agy-card-name-row { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; min-width: 0; }
.agy-card-name { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.agy-card-email { font-size: var(--fg-fs-xs); color: var(--fg-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.agy-pill {
  display: inline-flex; align-items: center; gap: 4px; padding: 1px 7px; border-radius: 999px;
  font-size: 11px; font-weight: var(--fg-w-medium); line-height: 1.45; white-space: nowrap;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); color: var(--fg-muted);
}
.agy-pill.is-ok { color: var(--fg-ok); border-color: color-mix(in srgb, var(--fg-ok) 42%, var(--fg-border)); background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface)); }
.agy-pill.is-info { color: var(--fg-info); border-color: color-mix(in srgb, var(--fg-info) 42%, var(--fg-border)); background: color-mix(in srgb, var(--fg-info) 11%, var(--fg-surface)); }
.agy-pill.is-warn { color: var(--fg-warn); border-color: color-mix(in srgb, var(--fg-warn) 45%, var(--fg-border)); background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface)); }
.agy-pill.is-err { color: var(--fg-err); border-color: color-mix(in srgb, var(--fg-err) 45%, var(--fg-border)); background: color-mix(in srgb, var(--fg-err) 11%, var(--fg-surface)); }
.agy-pill.is-accent { color: var(--fg-accent); border-color: color-mix(in srgb, var(--fg-accent) 42%, var(--fg-border)); background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface)); }
.agy-pill.is-violet { color: var(--fg-violet); border-color: color-mix(in srgb, var(--fg-violet) 42%, var(--fg-border)); background: color-mix(in srgb, var(--fg-violet) 11%, var(--fg-surface)); }
.agy-pill.is-rank { font-weight: var(--fg-w-semibold); }
.warmup-section { display: grid; gap: 6px; padding-top: 4px; border-top: 1px dashed var(--fg-border); }
.warmup-label { font-size: 11px; font-weight: var(--fg-w-semibold); color: var(--fg-muted); }
.warmup-slots { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.warmup-slot-pill {
  display: inline-flex; align-items: center; gap: 3px; padding: 2px 5px;
  border-radius: 8px; border: 1px solid var(--fg-border-strong); background: var(--fg-surface-2);
}
.warmup-time-input {
  border: none; background: transparent; color: var(--fg-text);
  font-size: 12px; font-weight: var(--fg-w-medium); padding: 1px 2px; outline: none;
}
.warmup-slot-del {
  display: inline-flex; align-items: center; justify-content: center;
  width: 18px; height: 18px; border: none; border-radius: 5px;
  background: transparent; color: var(--fg-subtle); cursor: pointer; font-size: 13px; line-height: 1;
}
.warmup-slot-del:hover:not(:disabled) { background: color-mix(in srgb, var(--fg-err) 14%, transparent); color: var(--fg-err); }
.warmup-slot-del:disabled { opacity: 0.35; cursor: not-allowed; }
.warmup-scope-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.warmup-scope-btn {
  padding: 3px 9px; border-radius: 7px; font-size: 11.5px; cursor: pointer;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); color: var(--fg-muted);
}
.warmup-scope-btn.is-active {
  color: var(--fg-accent); border-color: color-mix(in srgb, var(--fg-accent) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface)); font-weight: var(--fg-w-semibold);
}
.warmup-acc-list { display: flex; flex-wrap: wrap; gap: 6px 10px; padding: 4px 2px 2px; }
.warmup-acc-chk {
  display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; color: var(--fg-text); cursor: pointer;
}
.warmup-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; padding-top: 2px; }
.warmup-actions-right { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.warmup-ext-banner {
  display: grid; gap: 5px; padding: 7px 9px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  font-size: 11.5px; line-height: 1.45; color: var(--fg-muted);
}
.warmup-ext-banner.is-ok {
  border-color: color-mix(in srgb, var(--fg-ok) 40%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 9%, var(--fg-surface));
  color: var(--fg-text);
}
.warmup-ext-banner.is-info {
  border-color: color-mix(in srgb, var(--fg-info) 36%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-info) 7%, var(--fg-surface));
}
.warmup-ext-banner.is-empty {
  padding: 5px 8px; font-size: 11px; color: var(--fg-subtle);
}
.warmup-ext-title { font-weight: var(--fg-w-medium); }
.warmup-ext-banner.is-ok .warmup-ext-title { color: var(--fg-ok); font-weight: var(--fg-w-semibold); }
.warmup-ext-list { display: flex; flex-wrap: wrap; gap: 4px; }
.warmup-ext-chip {
  display: inline-flex; align-items: center; padding: 1px 7px; border-radius: 999px;
  font-size: 10.5px; border: 1px solid var(--fg-border); background: var(--fg-surface); color: var(--fg-muted);
}
.warmup-ext-chip.is-ok {
  border-color: color-mix(in srgb, var(--fg-ok) 38%, var(--fg-border));
  color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 8%, var(--fg-surface));
}
.agy-quota-box {
  display: grid; gap: 6px; padding: 8px 9px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
}
.agy-pool-label { font-size: 10px; font-weight: var(--fg-w-semibold); letter-spacing: 0.04em; color: var(--fg-subtle); }
.agy-win-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.agy-win { display: grid; gap: 3px; min-width: 0; }
.agy-win.is-assumed-reset {
  padding: 5px 7px; border-radius: var(--fg-radius-sm);
  border: 1px dashed color-mix(in srgb, var(--fg-ok) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 8%, var(--fg-surface));
}
.agy-win-top { display: flex; justify-content: space-between; align-items: baseline; gap: 4px; font-size: var(--fg-fs-xs); }
.agy-win-name { color: var(--fg-muted); }
.agy-win-pct { font-family: var(--fg-mono); font-weight: var(--fg-w-semibold); }
.agy-win-pct.is-ok { color: var(--fg-ok); }
.agy-win-pct.is-info { color: var(--fg-info); }
.agy-win-pct.is-warn { color: var(--fg-warn); }
.agy-win-pct.is-err { color: var(--fg-err); }
.agy-bar { height: 5px; border-radius: 999px; background: color-mix(in srgb, var(--fg-muted) 20%, transparent); overflow: hidden; }
.agy-bar-fill { height: 100%; border-radius: 999px; background: var(--fg-ok); transition: width 200ms ease; }
.agy-bar-fill.is-info { background: var(--fg-info); }
.agy-bar-fill.is-warn { background: var(--fg-warn); }
.agy-bar-fill.is-err { background: var(--fg-err); }
.agy-win-reset { font-size: 11px; color: var(--fg-subtle); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.agy-win.is-assumed-reset .agy-win-reset { color: var(--fg-ok); }
.agy-secondary-strip {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px;
  padding: 5px 9px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  font-size: 11px; color: var(--fg-muted);
}
.agy-secondary-vals { display: inline-flex; align-items: center; gap: 8px; font-family: var(--fg-mono); }
.agy-sec-reset {
  padding: 1px 6px; border-radius: 999px; color: var(--fg-ok);
  border: 1px dashed color-mix(in srgb, var(--fg-ok) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 8%, var(--fg-surface));
  font-weight: var(--fg-w-semibold);
}
.agy-card-foot {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px;
  padding-top: 2px;
}
.agy-updated { font-size: 11px; color: var(--fg-subtle); }
.agy-card-actions { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.agy-unavail-box {
  display: grid; gap: 8px; padding: 12px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
}
`;

function rawPct(val: number | null | undefined): number | null {
  if (typeof val !== "number" || !Number.isFinite(val)) return null;
  return Math.max(0, Math.min(100, val));
}

function formatAgyPct(val: number | null | undefined): string {
  const raw = rawPct(val);
  if (raw === null) return "—";
  if (raw <= 0) return "0";
  if (raw < 5) {
    const floored = Math.floor(raw * 100) / 100;
    return floored <= 0 ? "<0.01" : String(floored);
  }
  return String(Math.round(raw));
}

function clampPct(val: number | null | undefined): number | null {
  const raw = rawPct(val);
  if (raw === null) return null;
  if (raw > 0 && raw < 5) {
    const floored = Math.floor(raw * 100) / 100;
    return floored <= 0 ? 0.01 : floored;
  }
  return Math.round(raw);
}

function formatThresholdPct(val: number | null | undefined, fallback = 10): string {
  const num = typeof val === "number" && Number.isFinite(val) ? Math.max(0, Math.min(50, val)) : fallback;
  return String(num);
}

function pctToneClass(pct: number | null): string {
  if (pct === null) return "";
  if (pct < 15) return "is-err";
  if (pct < 45) return "is-warn";
  if (pct < 80) return "is-info";
  return "is-ok";
}

function formatDurationShort(ms: number): string {
  const mins = Math.max(1, Math.round(ms / 60000));
  const days = Math.floor(mins / 1440);
  const hours = Math.floor((mins % 1440) / 60);
  const remMins = mins % 60;
  const zh = getLang() === "zh";
  if (days > 0) return zh ? `${days} 天 ${hours} 小时` : `${days}d ${hours}h`;
  if (hours > 0) return zh ? `${hours} 小时 ${remMins} 分` : `${hours}h ${remMins}m`;
  return zh ? `${remMins} 分钟` : `${remMins}m`;
}

function isWindowResetPassed(win: AgyQuotaWindow | null | undefined, nowMs = Date.now()): boolean {
  if (!win) return false;
  if (typeof win.resetAtMs === "number" && Number.isFinite(win.resetAtMs)) {
    return win.resetAtMs <= nowMs;
  }
  return Boolean(win.isResetPassed);
}

function formatWindowReset(win: AgyQuotaWindow | null): string {
  if (!win) return t("agyResetUnknown");
  if (isWindowResetPassed(win)) return t("agyResetPassed");
  if (typeof win.resetAtMs !== "number" || !Number.isFinite(win.resetAtMs)) return t("agyResetUnknown");
  const diff = win.resetAtMs - Date.now();
  if (diff <= 0) return t("agyResetPassed");
  return t("agyResetIn", { time: formatDurationShort(diff) });
}

function formatUpdatedAge(ts: number | null): string {
  if (typeof ts !== "number" || !Number.isFinite(ts) || ts <= 0) return t("agyUpdatedUnknown");
  const diff = Date.now() - ts;
  if (diff < 60000) return t("agyUpdatedJustNow");
  return t("agyUpdatedAgo", { age: formatDurationShort(diff) });
}

export function getGeminiPool(acc: AgyAccountItem): AgyQuotaPool | null {
  return acc.pools.find((p) => p.poolKey === "shared_gemini_main") || null;
}

function getSecondaryPool(acc: AgyAccountItem, gemini: AgyQuotaPool | null): AgyQuotaPool | null {
  return acc.pools.find((p) => p.poolKey === "shared_3p_pool" || (gemini !== null && p !== gemini)) || null;
}

function isGeminiWeeklyExhausted(acc: AgyAccountItem): boolean {
  const g = getGeminiPool(acc);
  const w = g?.weekly;
  if (!w) return false;
  const pct = rawPct(w.remainingPct);
  return pct !== null && pct <= 0 && !isWindowResetPassed(w);
}

const AGY_TAIL_WEEKLY_PCT = 5;
const AGY_LOW_WEEKLY_WARNING_PCT = 15;
const AGY_ABUNDANT_WEEKLY_PCT = 50;
const AGY_ABUNDANT_SURPLUS_MIN_COUNT = 2;

function isGeminiTailAccount(acc: AgyAccountItem): boolean {
  const g = getGeminiPool(acc);
  const w = g?.weekly;
  if (!w || isWindowResetPassed(w)) return false;
  return typeof w.remainingPct === "number" && Number.isFinite(w.remainingPct) && w.remainingPct > 0 && w.remainingPct < AGY_TAIL_WEEKLY_PCT;
}

function isGeminiEligible(acc: AgyAccountItem, bufferPct = 10): boolean {
  if (!acc.switchable) return false;
  const g = getGeminiPool(acc);
  const w = g?.weekly;
  if (!w) return false;
  const wp = typeof w.remainingPct === "number" && Number.isFinite(w.remainingPct) ? w.remainingPct : null;
  if (wp === null || wp < AGY_TAIL_WEEKLY_PCT) return false;
  const fh = g?.fiveHour;
  if (fh) {
    const fp = typeof fh.remainingPct === "number" && Number.isFinite(fh.remainingPct) ? fh.remainingPct : null;
    if (fp !== null && fp <= bufferPct && !isWindowResetPassed(fh)) {
      return false;
    }
  }
  return true;
}

function sortAccounts(accounts: AgyAccountItem[], bufferPct = 10): AgyAccountItem[] {
  // Prefer backend canonical switchRank when present so UI order always matches real switch order.
  if (accounts.length > 0 && accounts.every((a) => typeof a.switchRank === "number" && Number.isFinite(a.switchRank))) {
    return [...accounts].sort((a, b) => {
      const aActive = a.isActive ? 0 : 1;
      const bActive = b.isActive ? 0 : 1;
      if (aActive !== bActive) return aActive - bActive;
      const aUnavail = !a.isActive && !a.switchable ? 1 : 0;
      const bUnavail = !b.isActive && !b.switchable ? 1 : 0;
      if (aUnavail !== bUnavail) return aUnavail - bUnavail;
      return (a.switchRank as number) - (b.switchRank as number);
    });
  }
  const now = Date.now();
  let abundantStandbyCount = 0;
  for (const acc of accounts) {
    if (acc.isActive || !acc.switchable || acc.autoSwitchEnabled === false || acc.switchGroup === "manual_only") continue;
    if (typeof acc.quotaUpdatedAtMs === "number" && Number.isFinite(acc.quotaUpdatedAtMs) && acc.quotaUpdatedAtMs > now) continue;
    const g = getGeminiPool(acc);
    const w = g?.weekly;
    const fh = g?.fiveHour;
    const wPassed = isWindowResetPassed(w, now);
    const fhPassed = isWindowResetPassed(fh, now);
    const hp = typeof fh?.remainingPct === "number" && Number.isFinite(fh.remainingPct) ? fh.remainingPct : null;
    if (wPassed) {
      const eff5hVal = fhPassed || typeof fh?.resetAtMs !== "number" ? 100 : (hp ?? 100);
      if (eff5hVal > bufferPct || fhPassed) abundantStandbyCount += 1;
      continue;
    }
    const wp = typeof w?.remainingPct === "number" && Number.isFinite(w.remainingPct) ? w.remainingPct : null;
    if (wp === null || (hp === null && !fhPassed)) continue;
    const eff5hVal = fhPassed ? 100 : (hp ?? -1);
    if (wp >= AGY_ABUNDANT_WEEKLY_PCT && eff5hVal > bufferPct) {
      abundantStandbyCount += 1;
    }
  }
  const surplusActive = abundantStandbyCount >= AGY_ABUNDANT_SURPLUS_MIN_COUNT;

  const rankBucket = (acc: AgyAccountItem): number => {
    if (acc.isActive) return 0;
    if (!acc.switchable) return 8;
    if (acc.autoSwitchEnabled === false || acc.switchGroup === "manual_only") return 7;
    const g = getGeminiPool(acc);
    const w = g?.weekly;
    const fh = g?.fiveHour;
    const wPassed = isWindowResetPassed(w, now);
    const fhPassed = isWindowResetPassed(fh, now);
    const hp = typeof fh?.remainingPct === "number" && Number.isFinite(fh.remainingPct) ? fh.remainingPct : null;
    if (wPassed) {
      const eff5h = fhPassed || typeof fh?.resetAtMs !== "number" ? 100 : (hp ?? 100);
      return eff5h <= bufferPct && !fhPassed ? 5 : 2;
    }
    const wp = typeof w?.remainingPct === "number" && Number.isFinite(w.remainingPct) ? w.remainingPct : null;
    if (wp === null || (hp === null && !fhPassed)) return 8;
    const eff5h = fhPassed ? 100 : (hp ?? -1);
    if (wp <= 0) return 6;
    if (wp < AGY_TAIL_WEEKLY_PCT) return eff5h > bufferPct ? 4 : 5;
    if (eff5h <= bufferPct) return 5;
    if (surplusActive && wp < AGY_LOW_WEEKLY_WARNING_PCT) return 3;
    return 1;
  };
  const futureReset = (win: AgyQuotaWindow | null | undefined, allowProjected = false): number => {
    if (allowProjected && win?.isProjected === true && typeof win.projectedNextResetAtMs === "number" && Number.isFinite(win.projectedNextResetAtMs) && win.projectedNextResetAtMs > now) {
      return win.projectedNextResetAtMs;
    }
    if (!win || typeof win.resetAtMs !== "number" || !Number.isFinite(win.resetAtMs) || win.resetAtMs <= now) {
      return Number.POSITIVE_INFINITY;
    }
    return win.resetAtMs;
  };
  const eff5h = (acc: AgyAccountItem): number => {
    const fh = getGeminiPool(acc)?.fiveHour;
    if (isWindowResetPassed(fh, now) || typeof fh?.resetAtMs !== "number") return 100;
    return typeof fh.remainingPct === "number" && Number.isFinite(fh.remainingPct) ? fh.remainingPct : -1;
  };
  return [...accounts].sort((a, b) => {
    const ba = rankBucket(a);
    const bb = rankBucket(b);
    if (ba !== bb) return ba - bb;
    const ga = getGeminiPool(a);
    const gb = getGeminiPool(b);
    if (ba === 5) {
      const fa = futureReset(ga?.fiveHour);
      const fb = futureReset(gb?.fiveHour);
      if (fa !== fb) return fa - fb;
      const wa = futureReset(ga?.weekly, true);
      const wb = futureReset(gb?.weekly, true);
      if (wa !== wb) return wa - wb;
      const eha = eff5h(a);
      const ehb = eff5h(b);
      if (eha !== ehb) return ehb - eha;
      return a.accountId.localeCompare(b.accountId);
    }
    if (ba === 2) {
      const wa = futureReset(ga?.weekly, true);
      const wb = futureReset(gb?.weekly, true);
      if (wa !== wb) return wa - wb;
      const oa = typeof ga?.weekly?.resetAtMs === "number" && Number.isFinite(ga.weekly.resetAtMs) ? ga.weekly.resetAtMs : Number.POSITIVE_INFINITY;
      const ob = typeof gb?.weekly?.resetAtMs === "number" && Number.isFinite(gb.weekly.resetAtMs) ? gb.weekly.resetAtMs : Number.POSITIVE_INFINITY;
      if (oa !== ob) return oa - ob;
      const fa = futureReset(ga?.fiveHour);
      const fb = futureReset(gb?.fiveHour);
      if (fa !== fb) return fa - fb;
      const eha = eff5h(a);
      const ehb = eff5h(b);
      if (eha !== ehb) return ehb - eha;
      return a.accountId.localeCompare(b.accountId);
    }
    const wa = futureReset(ga?.weekly);
    const wb = futureReset(gb?.weekly);
    if (wa !== wb) return wa - wb;
    const fa = futureReset(ga?.fiveHour);
    const fb = futureReset(gb?.fiveHour);
    if (fa !== fb) return fa - fb;
    const wpa = ga?.weekly?.remainingPct ?? -1;
    const wpb = gb?.weekly?.remainingPct ?? -1;
    if (wpa !== wpb) return wpb - wpa;
    const eha = eff5h(a);
    const ehb = eff5h(b);
    if (eha !== ehb) return ehb - eha;
    return a.accountId.localeCompare(b.accountId);
  });
}

function formatRetryTimeLabel(ms: number | null | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms <= 0) return "—";
  const diff = ms - Date.now();
  if (diff > 0 && diff < 24 * 3600 * 1000) {
    return formatDurationShort(diff);
  }
  return formatCompactMonthDayTime(ms / 1000) || formatClockTime(ms / 1000);
}

function directRefreshPolicyTip(acc: AgyAccountItem, directEnabled: boolean): string {
  const pol = acc.directRefreshPolicy;
  if (!pol || pol.eligible) {
    return !acc.isActive && !directEnabled ? t("agyRefreshDirectDisabledTip") : "";
  }
  switch (pol.reason) {
    case "direct_query_disabled":
      return t("agyRefreshDirectDisabledTip");
    case "weekly_exhausted_waiting_reset":
      return t("agyDirectWaitingResetTip", { time: formatRetryTimeLabel(pol.nextEligibleAtMs) });
    case "weekly_exhausted_unknown_reset":
      return t("agyDirectWaitingResetUnknownTip");
    case "cycle_cache_valid":
      return t("agyDirectCacheValidTip");
    case "already_calibrated":
      return t("agyDirectAlreadyCalibratedTip", { time: formatRetryTimeLabel(pol.nextEligibleAtMs) });
    case "cooldown":
    case "rate_limited_429":
      return t("agyDirectCooldownTip", { time: formatRetryTimeLabel(pol.nextEligibleAtMs) });
    default:
      return t("agyToastRefreshBlocked");
  }
}

function sourceLabel(src: AgyActiveSource): string {
  switch (src) {
    case "host_live": return t("agySrcHostLive");
    case "os_credential": return t("agySrcOsCred");
    case "desktop_db": return t("agySrcDesktopDb");
    case "cli": return t("agySrcCli");
    case "store_cached": return t("agySrcStoreCached");
    default: return t("agySrcNone");
  }
}

function unavailableMessage(reason: string | null): string {
  switch (reason) {
    case "disabled_by_env": return t("agyUnavailableDisabled");
    case "node_not_found": return t("agyUnavailableNoNode");
    case "node_version_unsupported": return t("agyUnavailableNodeVer");
    case "viewer_not_found": return t("agyUnavailableNoViewer");
    case "viewer_invalid": return t("agyUnavailableInvalidViewer");
    case "duplicate_owner": return t("agyUnavailableDuplicate");
    default: return t("agyUnavailableGeneric");
  }
}

function selectionReasonText(reason: AgySelectionReason): string {
  switch (reason) {
    case "earliest_weekly_reset": return t("agyReasonEarliestWeekly");
    case "earliest_five_hour_reset": return t("agyReasonEarliest5h");
    case "highest_weekly_balance": return t("agyReasonHighestWeekly");
    case "highest_five_hour_balance": return t("agyReasonHighest5h");
    default: return t("agyReasonOnlyCandidate");
  }
}

function eventOutcomeText(outcome: AgyAutoSwitchLastEvent["outcome"]): string {
  switch (outcome) {
    case "restart_scheduled": return t("agyOutcomeScheduled");
    case "verified": return t("agyOutcomeVerified");
    case "blocked": return t("agyOutcomeBlocked");
    default: return t("agyOutcomeFailed");
  }
}

function switchBlockReasonMessage(reason: string | null | undefined): string {
  switch (reason) {
    case "restart_pending": return t("agySwitchBlockedRestartPending");
    case "concurrent_in_flight": return t("agySwitchBlockedConcurrent");
    case "desktop_executable_not_found": return t("agySwitchBlockedNoDesktop");
    case "account_suspended": return t("agySwitchBlockedSuspended");
    case "target_auth_invalid": return t("agySwitchBlockedAuthInvalid");
    case "missing_target_refresh_token": return t("agySwitchBlockedMissingToken");
    case "source_account_changed": return t("agySwitchBlockedSourceChanged");
    case "switch_aborted": return t("agySwitchBlockedAborted");
    case "switch_lock_busy": return t("agySwitchBlockedLockBusy");
    case "generation_in_progress": return t("agySwitchBlockedGenInProgress");
    case "invalid_confirmation_id": return t("agySwitchBlockedInvalidConfirm");
    case "account_not_found": return t("agySwitchBlockedNotFound");
    default: return t("agyToastSwitchBlocked");
  }
}

const AGY_QUOTA_FRESH_MS = 5 * 60 * 1000;

function getAccountQuotaConfidence(
  acc: AgyAccountItem,
  nowMs = Date.now(),
): { label: string; tip: string; cls: string } | null {
  const gemini = getGeminiPool(acc);
  const assumedReset =
    !acc.isActive &&
    (isWindowResetPassed(gemini?.weekly, nowMs) || isWindowResetPassed(gemini?.fiveHour, nowMs));
  if (assumedReset) {
    return {
      label: t("agyConfidenceAssumedReset"),
      tip: t("agyConfidenceAssumedResetTip"),
      cls: "is-accent",
    };
  }
  const updatedAt = acc.quotaUpdatedAtMs;
  if (typeof updatedAt === "number" && Number.isFinite(updatedAt) && updatedAt > 0) {
    const ageMs = nowMs - updatedAt;
    if (ageMs >= 0 && ageMs <= AGY_QUOTA_FRESH_MS) {
      return {
        label: t("agyConfidenceVerified"),
        tip: t("agyConfidenceVerifiedTip"),
        cls: "is-ok",
      };
    }
    return {
      label: t("agyConfidenceCached"),
      tip: t("agyConfidenceCachedTip"),
      cls: "is-warn",
    };
  }
  return null;
}

function autoStatusMeta(auto: AgyAutoSwitchState): { label: string; cls: string } {
  if (auto.reasonCode === "viewer_auto_switch_enabled") {
    return { label: t("agyAutoStatusYielded"), cls: "is-warn" };
  }
  if (auto.reasonCode === "deferred_codex_busy") {
    return { label: t("agyAutoStatusCodexBusy"), cls: "is-warn" };
  }
  switch (auto.status) {
    case "watching": return { label: t("agyAutoStatusWatching"), cls: "is-ok" };
    case "blocked_no_candidates": return { label: t("agyAutoStatusNoCandidates"), cls: "is-warn" };
    case "cooldown": return { label: t("agyAutoStatusCooldown"), cls: "is-warn" };
    case "switching": return { label: t("agyAutoStatusSwitching"), cls: "is-accent" };
    case "waiting_idle": return { label: t("agyAutoStatusWaitingIdle"), cls: "is-accent" };
    case "error": return { label: t("agyAutoStatusError"), cls: "is-err" };
    default: return { label: t("agyAutoStatusDisabled"), cls: "is-warn" };
  }
}

function isTrustedGoogleChooserUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && parsed.hostname === "accounts.google.com";
  } catch {
    return false;
  }
}

function isTrustedGoogleOAuthUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return (
      parsed.protocol === "https:" &&
      parsed.hostname === "accounts.google.com" &&
      parsed.pathname === "/o/oauth2/v2/auth"
    );
  } catch {
    return false;
  }
}

function oauthLoginReasonMessage(reason: string | null | undefined): string {
  switch (reason) {
    case "oauth_client_unavailable":
      return t("agyOAuthErrClientUnavail");
    case "oauth_server_bind_failed":
      return t("agyOAuthErrBindFailed");
    case "oauth_access_denied":
      return t("agyOAuthErrDenied");
    case "oauth_timeout":
      return t("agyOAuthErrTimeout");
    case "missing_target_refresh_token":
      return t("agyOAuthErrNoRefresh");
    case "oauth_exchange_failed":
      return t("agyOAuthErrExchange");
    case "oauth_userinfo_failed":
      return t("agyOAuthErrUserinfo");
    case "oauth_enroll_failed":
      return t("agyOAuthErrEnroll");
    default:
      return t("agyOAuthErrGeneric");
  }
}

function buildFallbackChooserUrl(email: string | null): string | null {
  if (!email) return null;
  const params = new URLSearchParams({
    Email: email,
    continue: "https://antigravity.google.com/",
  });
  return `https://accounts.google.com/AccountChooser?${params.toString()}`;
}

export interface AgyControllerOptions {
  app: App;
  surface: "sidebar" | "dashboard";
  isVisible: () => boolean;
  onStateChange?: () => void;
  isCodexEnabled?: () => boolean;
}

export class AgyAccountsController {
  private readonly app: App;
  private readonly surface: "sidebar" | "dashboard";
  private readonly isVisible: () => boolean;
  private readonly onStateChange?: () => void;
  private readonly isCodexEnabled?: () => boolean;

  public overview: AgyOverviewPayload | null = null;
  public loading = false;
  public loadError = false;

  private hostEl: HTMLElement | null = null;
  private lastHtml = "";
  private pollTimer: number | null = null;
  private inFlightOverviewPromise: Promise<boolean> | null = null;
  private overviewReqSeq = 0;
  private refreshingAll = false;
  private busyAccountId: string | null = null;
  private switchingAccountId: string | null = null;
  private autoSwitchSaving = false;
  private showAddGuide = false;
  private showAdvanced = false;
  private showWarmupDetails = false;
  private warmupDraft: { enabled: boolean; times: string[] } | null = null;
  private warmupSaving = false;
  private warmupRunning = false;
  private oauthLogin: AgyOAuthLoginPayload | null = null;
  private oauthBusy = false;
  private oauthPollTimer: number | null = null;
  private lastSwitchHandoff: { targetEmail: string | null; handoffUrl: string | null; switchMode?: AgySwitchMode | null } | null = null;
  private pollErrorCount = 0;
  private disposed = false;

  constructor(options: AgyControllerOptions) {
    this.app = options.app;
    this.surface = options.surface;
    this.isVisible = options.isVisible;
    this.onStateChange = options.onStateChange;
    this.isCodexEnabled = options.isCodexEnabled;
  }

  public mount(container: HTMLElement | null): void {
    if (this.hostEl !== container) {
      this.hostEl = container;
      this.lastHtml = "";
    }
    this.render(true);
    this.syncPolling();
  }

  public dispose(): void {
    this.disposed = true;
    this.stopPolling();
    this.stopOAuthPolling();
    this.hostEl = null;
    this.lastHtml = "";
  }

  private stopOAuthPolling(): void {
    if (this.oauthPollTimer !== null) {
      window.clearTimeout(this.oauthPollTimer);
      this.oauthPollTimer = null;
    }
  }

  public stopPolling(): void {
    if (this.pollTimer !== null) {
      window.clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
  }

  public syncPolling(): void {
    if (this.disposed) return;
    this.stopPolling();
    if (document.hidden) return;
    const pendingRestart = this.overview?.switchState?.status === "restart_pending";
    const visible = this.isVisible();
    const baseMs = pendingRestart ? 3000 : visible ? 5000 : 60000;
    let delayMs = Math.min(120000, baseMs * Math.pow(2, Math.min(3, this.pollErrorCount)));
    if (this.pollErrorCount === 0 && this.overview?.accounts?.length) {
      const nowMs = Date.now();
      let earliestResetDelay = Number.POSITIVE_INFINITY;
      for (const acc of this.overview.accounts) {
        for (const pool of acc.pools) {
          for (const win of [pool.fiveHour, pool.weekly]) {
            if (win && typeof win.resetAtMs === "number" && Number.isFinite(win.resetAtMs) && win.resetAtMs > nowMs) {
              earliestResetDelay = Math.min(earliestResetDelay, win.resetAtMs - nowMs + 4000);
            }
          }
        }
      }
      if (Number.isFinite(earliestResetDelay)) {
        delayMs = Math.min(delayMs, Math.max(1500, earliestResetDelay));
      }
    }
    this.pollTimer = window.setTimeout(() => {
      this.pollTimer = null;
      if (this.disposed) return;
      if (!document.hidden) {
        void this.fetchOverview(true).finally(() => this.syncPolling());
      }
    }, delayMs);
  }

  public async fetchOverview(silent = false, options?: { force?: boolean }): Promise<boolean> {
    if (this.disposed) return false;
    if (!options?.force && this.inFlightOverviewPromise) {
      return await this.inFlightOverviewPromise;
    }
    const reqSeq = ++this.overviewReqSeq;
    if (!silent && !this.overview) {
      this.loading = true;
      this.render();
    }
    let runPromise!: Promise<boolean>;
    runPromise = (async () => {
      let ok = false;
      try {
        const res = await this.app.callServerTool({
          name: MCP_TOOLS.AGY_APP_OVERVIEW,
          arguments: { includeAutoSwitch: true },
        });
        if (this.disposed || reqSeq !== this.overviewReqSeq) return false;
        if (res?.isError) {
          this.loadError = true;
          this.pollErrorCount += 1;
        } else {
          const data = extractStructuredPayload<AgyOverviewPayload>(res);
          if (data && data.schemaVersion === 1) {
            this.overview = data;
            this.loadError = false;
            this.pollErrorCount = 0;
            ok = true;
            if (
              data.switchState?.status === "failed" ||
              data.switchState?.status === "verified" ||
              (data.switchState?.status === "idle" &&
                this.lastSwitchHandoff?.targetEmail &&
                data.active?.email === this.lastSwitchHandoff.targetEmail)
            ) {
              this.lastSwitchHandoff = null;
            }
          } else {
            this.loadError = true;
            this.pollErrorCount += 1;
          }
        }
      } catch {
        if (!this.disposed && reqSeq === this.overviewReqSeq) {
          this.loadError = true;
          this.pollErrorCount += 1;
        }
      } finally {
        if (this.inFlightOverviewPromise === runPromise) {
          this.inFlightOverviewPromise = null;
        }
        if (reqSeq === this.overviewReqSeq) {
          this.loading = false;
          if (!this.disposed) {
            this.onStateChange?.();
            this.render();
            this.syncPolling();
          }
        }
      }
      return ok;
    })();
    this.inFlightOverviewPromise = runPromise;
    return await runPromise;
  }

  public async handleClick(button: HTMLButtonElement): Promise<boolean> {
    const action = button.dataset.agyAction;
    if (!action) return false;

    if (action === "retry" || action === "refresh-all") {
      await this.refreshAllAccounts();
      return true;
    }
    if (action === "refresh-one") {
      const accountId = button.dataset.agyAccountId;
      if (accountId) await this.refreshSingleAccount(accountId);
      return true;
    }
    if (action === "switch") {
      const accountId = button.dataset.agyAccountId;
      if (accountId) await this.switchAccount(accountId);
      return true;
    }
    if (action === "toggle-add-guide") {
      this.showAddGuide = !this.showAddGuide;
      if (this.showAddGuide && this.oauthLogin && this.oauthLogin.status !== "pending") {
        this.oauthLogin = null;
      }
      this.render();
      return true;
    }
    if (action === "start-oauth-login") {
      await this.startOAuthLogin();
      return true;
    }
    if (action === "cancel-oauth-login") {
      await this.cancelOAuthLogin();
      return true;
    }
    if (action === "open-oauth-url") {
      const url = this.oauthLogin?.authUrl || button.dataset.agyUrl || "";
      if (isTrustedGoogleOAuthUrl(url)) {
        await openExternalLink(this.app, url);
      }
      return true;
    }
    if (action === "copy-oauth-url") {
      const url = this.oauthLogin?.authUrl || button.dataset.agyUrl || "";
      if (isTrustedGoogleOAuthUrl(url)) {
        await copyWithFeedback(url, t("agyOAuthUrlCopied"));
      }
      return true;
    }
    if (action === "detect-desktop-account") {
      await this.refreshAllAccounts();
      return true;
    }
    if (action === "toggle-advanced") {
      this.showAdvanced = !this.showAdvanced;
      this.render();
      return true;
    }
    if (action === "toggle-warmup-details") {
      this.showWarmupDetails = !this.showWarmupDetails;
      this.render();
      return true;
    }
    if (action === "toggle-warmup") {
      if (this.warmupSaving || this.warmupRunning) return true;
      const draft = this.collectWarmupDraft();
      const nextEnabled = !draft.enabled;
      this.warmupDraft = { ...draft, enabled: nextEnabled };
      await this.saveWarmupConfig(this.warmupDraft);
      return true;
    }
    if (action === "warmup-add-slot") {
      if (this.warmupSaving || this.warmupRunning) return true;
      const draft = this.collectWarmupDraft();
      if (draft.times.length < 6) {
        const candidates = ["08:00", "13:00", "18:00", "09:00", "14:00", "20:00", "07:00", "12:00"];
        const nextSlot = candidates.find((c) => !draft.times.includes(c)) || "12:00";
        this.warmupDraft = { ...draft, times: [...draft.times, nextSlot] };
        this.render();
      }
      return true;
    }
    if (action === "warmup-del-slot") {
      if (this.warmupSaving || this.warmupRunning) return true;
      const idx = Number(button.dataset.slotIdx ?? -1);
      const draft = this.collectWarmupDraft();
      if (idx >= 0 && idx < draft.times.length && draft.times.length > 1) {
        draft.times.splice(idx, 1);
        this.warmupDraft = draft;
        this.render();
      }
      return true;
    }
    if (action === "warmup-save") {
      if (this.warmupSaving || this.warmupRunning) return true;
      const { draft, invalid } = this.collectWarmupDraftStrict();
      if (invalid) {
        showToast(t("agyToastAutoFailed"), true);
        return true;
      }
      await this.saveWarmupConfig(draft);
      return true;
    }
    if (action === "warmup-run-now") {
      if (this.warmupSaving || this.warmupRunning) return true;
      await this.runWarmupNow();
      return true;
    }
    if (action === "dismiss-switch-banner") {
      if (this.autoSwitchSaving) return true;
      await this.dismissSwitchNotice();
      return true;
    }
    if (action === "remove-account") {
      const accountId = button.dataset.agyAccountId;
      if (accountId) await this.removeAccount(accountId);
      return true;
    }
    if (action === "toggle-auto") {
      const auto = this.overview?.autoSwitch;
      if (!auto || this.autoSwitchSaving) return true;
      await this.updateAutoSwitch({ enabled: !auto.enabled });
      return true;
    }
    if (action === "toggle-proactive") {
      const auto = this.overview?.autoSwitch;
      if (!auto || !auto.enabled || this.autoSwitchSaving) return true;
      await this.updateAutoSwitch({ proactiveEarliestReset: !auto.proactiveEarliestReset });
      return true;
    }
    if (action === "set-auto-resume-mode") {
      const auto = this.overview?.autoSwitch;
      if (!auto || !auto.enabled || this.autoSwitchSaving) return true;
      const mode = button.dataset.resumeMode as AgyAutoResumeMode | undefined;
      if (mode === "notify_in_place" || mode === "structured_handoff" || mode === "off") {
        const current: AgyAutoResumeMode =
          auto.autoResumeMode || (auto.autoResumeAfterSwitch === false ? "off" : "structured_handoff");
        if (current !== mode) {
          await this.updateAutoSwitch({ autoResumeMode: mode });
        }
      }
      return true;
    }
    if (action === "toggle-direct-query") {
      if (!this.overview || this.autoSwitchSaving) return true;
      await this.updateAutoSwitch({ directBackupQueryEnabled: !this.overview.directBackupQueryEnabled });
      return true;
    }
    if (action === "toggle-seamless-reload") {
      if (!this.overview || this.autoSwitchSaving) return true;
      const current = this.overview.seamlessReloadEnabled !== false;
      await this.updateAutoSwitch({ seamlessReloadEnabled: !current });
      return true;
    }
    if (action === "set-remote-client-mode") {
      if (!this.overview || this.autoSwitchSaving) return true;
      const mode = button.dataset.remoteMode as AgyRemoteClientMode | undefined;
      if (mode === "desktop_only" || mode === "web" || mode === "mobile_app") {
        if ((this.overview.remoteClientMode || "mobile_app") !== mode) {
          await this.updateAutoSwitch({ remoteClientMode: mode });
        }
      }
      return true;
    }
    if (action === "toggle-mobile-guard") {
      if (!this.overview || this.autoSwitchSaving) return true;
      const current = this.overview.mobileRemoteGuardEnabled === true;
      await this.updateAutoSwitch({ mobileRemoteGuardEnabled: !current });
      return true;
    }
    if (action === "toggle-remote-full-restart") {
      if (!this.overview || this.autoSwitchSaving) return true;
      const current = this.overview.remotePreferFullRestart === true;
      await this.updateAutoSwitch({ remotePreferFullRestart: !current });
      return true;
    }
    if (action === "toggle-mobile-ready") {
      const accountId = button.dataset.agyAccountId;
      if (!accountId || !this.overview || this.autoSwitchSaving) return true;
      const targetAcc = this.overview.accounts.find((a) => a.accountId === accountId);
      if (!targetAcc || targetAcc.remoteSupported === false) return true;
      await this.updateAutoSwitch({
        mobileReadyAccountId: accountId,
        mobileReady: targetAcc.mobileReady !== true,
      });
      return true;
    }
    if (action === "toggle-auto-switch") {
      const accountId = button.dataset.agyAccountId;
      if (!accountId || !this.overview || this.autoSwitchSaving) return true;
      const targetAcc = this.overview.accounts.find((a) => a.accountId === accountId);
      if (!targetAcc) return true;
      await this.updateAutoSwitch({
        autoSwitchAccountId: accountId,
        autoSwitchEnabled: targetAcc.autoSwitchEnabled === false,
      });
      return true;
    }
    if (action === "enable-direct-query") {
      if (!this.overview || this.autoSwitchSaving) return true;
      await this.updateAutoSwitch({ directBackupQueryEnabled: true });
      return true;
    }
    if (action === "save-buffer") {
      const auto = this.overview?.autoSwitch;
      if (!auto || this.autoSwitchSaving) return true;
      const input = this.hostEl?.querySelector<HTMLInputElement>("[data-agy-buffer-input]");
      const rawStr = (input?.value ?? "").trim();
      const raw = rawStr === "" ? Number.NaN : Number(rawStr);
      if (!Number.isFinite(raw) || raw < 0 || raw > 50) {
        showToast(t("agyToastAutoFailed"), true);
        return true;
      }
      await this.updateAutoSwitch({ lowQuotaThresholdPct: raw });
      return true;
    }
    if (action === "open-chooser") {
      const url = button.dataset.agyUrl || "";
      if (isTrustedGoogleChooserUrl(url)) {
        await openExternalLink(this.app, url);
      }
      return true;
    }
    if (action === "copy-email") {
      const email = button.dataset.agyEmail || "";
      if (email) {
        await copyWithFeedback(email, t("agyEmailCopied"));
      }
      return true;
    }
    return false;
  }

  private getSavedWarmupConfig(): { enabled: boolean; times: string[] } {
    const cfg = this.overview?.warmup?.config;
    const times = Array.isArray(cfg?.times) && cfg.times.length ? [...cfg.times] : ["08:00"];
    return { enabled: Boolean(cfg?.enabled), times };
  }

  private collectWarmupDraftStrict(): { draft: { enabled: boolean; times: string[] }; invalid: boolean } {
    const base = this.warmupDraft || this.getSavedWarmupConfig();
    const inputs = Array.from(this.hostEl?.querySelectorAll<HTMLInputElement>("[data-agy-warmup-time]") || []);
    if (!inputs.length) {
      return { draft: { enabled: base.enabled, times: [...base.times] }, invalid: false };
    }
    const timeRe = /^([01]\d|2[0-3]):([0-5]\d)$/;
    const times: string[] = [];
    let invalid = false;
    for (const inp of inputs) {
      const val = (inp.value || "").trim();
      if (!timeRe.test(val)) {
        invalid = true;
        continue;
      }
      if (!times.includes(val)) times.push(val);
    }
    times.sort();
    return {
      draft: { enabled: base.enabled, times: times.length ? times.slice(0, 6) : ["08:00"] },
      invalid,
    };
  }

  private collectWarmupDraft(): { enabled: boolean; times: string[] } {
    return this.collectWarmupDraftStrict().draft;
  }

  private async saveWarmupConfig(cfg: { enabled: boolean; times: string[] }): Promise<void> {
    this.warmupSaving = true;
    this.render();
    try {
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_WARMUP,
        arguments: { action: "configure", enabled: cfg.enabled, times: cfg.times },
      });
      if (this.disposed) return;
      const payload = extractStructuredPayload<{ ok?: boolean; warmup?: AgyWarmupStatus }>(res);
      if (payload?.warmup && this.overview) {
        this.overview = { ...this.overview, warmup: payload.warmup };
        this.warmupDraft = {
          enabled: Boolean(payload.warmup.config.enabled),
          times: payload.warmup.config.times.length ? [...payload.warmup.config.times] : ["08:00"],
        };
        showToast(t("agyWarmupSavedToast"));
      } else {
        showToast(t("agyToastAutoFailed"), true);
      }
    } catch {
      showToast(t("agyToastAutoFailed"), true);
    } finally {
      this.warmupSaving = false;
      this.render();
    }
  }

  private async runWarmupNow(): Promise<void> {
    this.warmupRunning = true;
    this.render();
    try {
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_WARMUP,
        arguments: { action: "run_now" },
      });
      if (this.disposed) return;
      const payload = extractStructuredPayload<{ ok?: boolean; warmup?: AgyWarmupStatus; run?: AgyWarmupRunEntry }>(res);
      if (payload?.warmup && this.overview) {
        this.overview = { ...this.overview, warmup: payload.warmup };
      }
      const runStatus = payload?.run?.status || payload?.warmup?.last_run?.status;
      if (payload?.ok || runStatus === "ok") {
        showToast(t("agyWarmupRunOkToast"));
      } else if (runStatus === "desktop_offline") {
        showToast(t("agyWarmupRunOfflineToast"), true);
      } else {
        showToast(t("agyWarmupRunFailToast"), true);
      }
    } catch {
      showToast(t("agyWarmupRunFailToast"), true);
    } finally {
      this.warmupRunning = false;
      this.render();
    }
  }

  private async startOAuthLogin(): Promise<void> {
    if (this.oauthBusy) return;
    this.oauthBusy = true;
    this.showAddGuide = true;
    this.render();
    try {
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_OAUTH_LOGIN,
        arguments: { action: "start" },
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgyOAuthLoginPayload>(res) : null;
      if (!data) {
        this.oauthLogin = {
          schemaVersion: 1,
          status: "failed",
          reason: "bridge_unavailable",
          authUrl: null,
          email: null,
          existed: false,
          expiresAtMs: null,
        };
        showToast(t("agyOAuthErrGeneric"), true);
        return;
      }
      this.oauthLogin = data;
      if (data.status === "pending" && isTrustedGoogleOAuthUrl(data.authUrl)) {
        showToast(t("agyOAuthStartedToast"));
        this.scheduleOAuthPoll();
        await openExternalLink(this.app, data.authUrl);
      } else if (data.status === "failed" || data.status === "expired") {
        showToast(oauthLoginReasonMessage(data.reason), true);
      }
    } catch {
      if (!this.disposed) {
        this.oauthLogin = {
          schemaVersion: 1,
          status: "failed",
          reason: "bridge_unavailable",
          authUrl: null,
          email: null,
          existed: false,
          expiresAtMs: null,
        };
        showToast(t("agyOAuthErrGeneric"), true);
      }
    } finally {
      this.oauthBusy = false;
      if (!this.disposed) this.render();
    }
  }

  private scheduleOAuthPoll(): void {
    this.stopOAuthPolling();
    if (this.disposed) return;
    this.oauthPollTimer = window.setTimeout(() => {
      this.oauthPollTimer = null;
      if (!this.disposed) void this.pollOAuthLogin();
    }, 1500);
  }

  private async pollOAuthLogin(): Promise<void> {
    if (this.disposed) return;
    try {
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_OAUTH_LOGIN,
        arguments: { action: "status" },
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgyOAuthLoginPayload>(res) : null;
      if (!data) {
        this.scheduleOAuthPoll();
        return;
      }
      this.oauthLogin = data;
      if (data.status === "pending") {
        this.render();
        this.scheduleOAuthPoll();
        return;
      }
      this.stopOAuthPolling();
      if (data.status === "completed") {
        const email = data.email || "";
        showToast(
          t(data.existed ? "agyOAuthSuccessUpdated" : "agyOAuthSuccessNew", { email }),
        );
        this.showAddGuide = false;
        this.oauthLogin = null;
        await this.fetchOverview(true, { force: true });
      } else if (data.status === "failed" || data.status === "expired") {
        showToast(oauthLoginReasonMessage(data.reason), true);
        this.render();
      } else {
        this.render();
      }
    } catch {
      if (!this.disposed && this.oauthLogin?.status === "pending") {
        this.scheduleOAuthPoll();
      }
    }
  }

  private async cancelOAuthLogin(): Promise<void> {
    if (this.oauthBusy) return;
    this.oauthBusy = true;
    this.stopOAuthPolling();
    this.render();
    try {
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_OAUTH_LOGIN,
        arguments: { action: "cancel" },
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgyOAuthLoginPayload>(res) : null;
      this.oauthLogin = data;
      if (data?.status === "completed") {
        const email = data.email || "";
        showToast(t(data.existed ? "agyOAuthSuccessUpdated" : "agyOAuthSuccessNew", { email }));
        this.showAddGuide = false;
        this.oauthLogin = null;
        await this.fetchOverview(true, { force: true });
      } else if (data?.status === "cancelled" || data?.status === "idle") {
        showToast(t("agyOAuthCancelledToast"));
      } else {
        showToast(oauthLoginReasonMessage(data?.reason), true);
      }
    } catch {
      if (!this.disposed) {
        this.oauthLogin = null;
        showToast(t("agyOAuthErrGeneric"), true);
      }
    } finally {
      this.oauthBusy = false;
      if (!this.disposed) this.render();
    }
  }

  private async refreshAllAccounts(): Promise<void> {
    if (this.refreshingAll) return;
    this.refreshingAll = true;
    this.render();
    try {
      await this.fetchOverview(true);
      const ov = this.overview;
      if (ov && ov.available && ov.viewerAvailable) {
        let updated = 0;
        let cached = 0;
        let waiting = 0;
        let backoff = 0;
        let failed = 0;
        let skipped = 0;
        for (const acc of ov.accounts) {
          if (this.disposed) break;
          const pol = acc.directRefreshPolicy;
          if (!acc.isActive) {
            if (!ov.directBackupQueryEnabled) {
              if (acc.quotaUpdatedAtMs) cached += 1;
              else skipped += 1;
              continue;
            }
            if (pol && !pol.eligible) {
              if (pol.reason === "weekly_exhausted_waiting_reset" || pol.reason === "weekly_exhausted_unknown_reset") {
                waiting += 1;
              } else if (pol.reason === "cycle_cache_valid" || pol.reason === "already_calibrated") {
                cached += 1;
              } else if (pol.reason === "cooldown" || pol.reason === "rate_limited_429") {
                backoff += 1;
              } else {
                skipped += 1;
              }
              continue;
            }
          }
          try {
            const res = await this.app.callServerTool({
              name: MCP_TOOLS.AGY_APP_REFRESH_QUOTA,
              arguments: { accountId: acc.accountId },
            });
            const data = !res?.isError ? extractStructuredPayload<AgyRefreshPayload>(res) : null;
            if (!data || data.status === "failed") failed += 1;
            else if (data.status === "updated") updated += 1;
            else if (data.status === "unchanged" || data.reason === "cycle_cache_valid" || data.reason === "already_calibrated") cached += 1;
            else if (data.reason === "weekly_exhausted_waiting_reset" || data.reason === "weekly_exhausted_unknown_reset") waiting += 1;
            else if (data.status === "backoff" || data.reason === "cooldown") backoff += 1;
            else skipped += 1;
          } catch {
            failed += 1;
          }
        }
        await this.fetchOverview(true);
        if (!this.disposed) {
          const parts: string[] = [];
          if (updated > 0) parts.push(t("agyRefreshSummaryUpdated", { n: updated }));
          if (cached > 0) parts.push(t("agyRefreshSummaryCached", { n: cached }));
          if (waiting > 0) parts.push(t("agyRefreshSummaryWaiting", { n: waiting }));
          if (backoff > 0) parts.push(t("agyRefreshSummaryBackoff", { n: backoff }));
          if (failed > 0) parts.push(t("agyRefreshSummaryFailed", { n: failed }));
          if (skipped > 0) parts.push(t("agyRefreshSummarySkipped", { n: skipped }));
          if (parts.length > 0) {
            showToast(t("agyRefreshSummary", { parts: parts.join(" · ") }), failed > 0);
          }
        }
      }
    } finally {
      this.refreshingAll = false;
      if (!this.disposed) this.render();
    }
  }

  private async refreshSingleAccount(accountId: string): Promise<void> {
    if (this.busyAccountId || this.switchingAccountId) return;
    this.busyAccountId = accountId;
    this.render();
    try {
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_REFRESH_QUOTA,
        arguments: { accountId },
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgyRefreshPayload>(res) : null;
      if (data?.account && this.overview) {
        this.overviewReqSeq += 1;
        this.overview = {
          ...this.overview,
          accounts: this.overview.accounts.map((acc) =>
            acc.accountId === data.account?.accountId
              ? {
                  ...data.account,
                  switchRank: data.account.switchRank ?? acc.switchRank,
                  switchGroup: data.account.switchGroup ?? acc.switchGroup,
                }
              : acc,
          ),
        };
        this.onStateChange?.();
        this.render();
      }
      if (!data) {
        showToast(t("agyToastRefreshFailed"), true);
      } else if (data.status === "updated") {
        showToast(t("agyToastRefreshed"));
      } else if (data.status === "unchanged") {
        showToast(t("agyToastRefreshUnchanged"));
      } else if (data.status === "backoff") {
        showToast(t("agyToastRefreshBackoff"), true);
      } else if (data.reason === "cooldown") {
        showToast(t("agyToastRefreshCooldown"));
      } else if (data.reason === "cycle_cache_valid") {
        showToast(t("agyToastRefreshCacheValid"));
      } else if (data.reason === "already_calibrated") {
        showToast(t("agyToastRefreshAlreadyCalibrated"));
      } else if (data.reason === "weekly_exhausted_waiting_reset") {
        showToast(t("agyToastRefreshWeeklyExhausted", { time: formatRetryTimeLabel(data.retryAtMs) }));
      } else if (data.reason === "weekly_exhausted_unknown_reset") {
        showToast(t("agyToastRefreshWeeklyExhaustedUnknown"));
      } else if (data.reason === "direct_query_disabled") {
        showToast(t("agyToastRefreshDirectDisabled"), true);
      } else if (data.status === "blocked" || data.status === "skipped") {
        showToast(t("agyToastRefreshBlocked"), true);
      } else {
        showToast(t("agyToastRefreshFailed"), true);
      }
      await this.fetchOverview(true, { force: true });
    } catch {
      if (!this.disposed) showToast(t("agyToastRefreshFailed"), true);
    } finally {
      this.busyAccountId = null;
      if (!this.disposed) this.render();
    }
  }

  private async dismissSwitchNotice(): Promise<void> {
    if (this.autoSwitchSaving) return;
    this.autoSwitchSaving = true;
    this.render();
    try {
      await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_SET_AUTO_SWITCH,
        arguments: { dismissSwitchNotice: true },
      });
      if (!this.disposed) {
        await this.fetchOverview(true, { force: true });
      }
    } catch {
      // Ignore dismiss error cleanly.
    } finally {
      this.autoSwitchSaving = false;
      if (!this.disposed) this.render();
    }
  }

  private async removeAccount(accountId: string): Promise<void> {
    if (this.busyAccountId || this.switchingAccountId) return;
    const acc = this.overview?.accounts.find((a) => a.accountId === accountId);
    const email = acc?.email || accountId;
    const ok = await confirmDialog({
      title: t("agyRemoveConfirmTitle"),
      message: t("agyRemoveConfirmMsg", { email }),
      confirmLabel: t("agyRemoveBtn"),
      tone: "danger",
    });
    if (!ok || this.disposed) return;
    this.busyAccountId = accountId;
    this.render();
    try {
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_REMOVE_ACCOUNT,
        arguments: { accountId },
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgyRemovePayload>(res) : null;
      if (data?.status === "removed") {
        showToast(t("agyToastRemoved"));
        await this.fetchOverview(true, { force: true });
      } else {
        showToast(t("agyToastRemoveFailed"), true);
      }
    } catch {
      if (!this.disposed) showToast(t("agyToastRemoveFailed"), true);
    } finally {
      this.busyAccountId = null;
      if (!this.disposed) this.render();
    }
  }

  private async updateAutoSwitch(patch: {
    enabled?: boolean;
    proactiveEarliestReset?: boolean;
    autoResumeMode?: AgyAutoResumeMode;
    autoResumeAfterSwitch?: boolean;
    lowQuotaThresholdPct?: number;
    directBackupQueryEnabled?: boolean;
    seamlessReloadEnabled?: boolean;
    remoteClientMode?: AgyRemoteClientMode;
    mobileRemoteGuardEnabled?: boolean;
    remotePreferFullRestart?: boolean;
    mobileReadyAccountId?: string;
    mobileReady?: boolean;
    autoSwitchAccountId?: string;
    autoSwitchEnabled?: boolean;
  }): Promise<void> {
    if (this.autoSwitchSaving) return;
    this.autoSwitchSaving = true;
    this.render();
    let shouldRefreshOverview = false;
    try {
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_SET_AUTO_SWITCH,
        arguments: patch,
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgySetAutoSwitchPayload>(res) : null;
      if (data?.autoSwitch && this.overview) {
        const hasAutoFields =
          patch.enabled !== undefined ||
          patch.proactiveEarliestReset !== undefined ||
          patch.autoResumeMode !== undefined ||
          patch.autoResumeAfterSwitch !== undefined ||
          patch.lowQuotaThresholdPct !== undefined;
        const directPersistedOk =
          patch.directBackupQueryEnabled === undefined ||
          data.directBackupQueryEnabled === patch.directBackupQueryEnabled;
        const seamlessPersistedOk =
          patch.seamlessReloadEnabled === undefined ||
          data.seamlessReloadEnabled === patch.seamlessReloadEnabled;
        const remoteModePersistedOk =
          patch.remoteClientMode === undefined ||
          data.remoteClientMode === patch.remoteClientMode;
        const mobileGuardPersistedOk =
          patch.mobileRemoteGuardEnabled === undefined ||
          data.mobileRemoteGuardEnabled === patch.mobileRemoteGuardEnabled;
        const remoteFullPersistedOk =
          patch.remotePreferFullRestart === undefined ||
          data.remotePreferFullRestart === patch.remotePreferFullRestart;
        const mobileReadyPersistedOk =
          patch.mobileReadyAccountId === undefined ||
          (data.updatedAccountMobileReady?.accountId === patch.mobileReadyAccountId &&
            data.updatedAccountMobileReady?.mobileReady === patch.mobileReady);
        const autoSwitchAccountPersistedOk =
          patch.autoSwitchAccountId === undefined ||
          (data.updatedAccountAutoSwitch?.accountId === patch.autoSwitchAccountId &&
            data.updatedAccountAutoSwitch?.autoSwitchEnabled === patch.autoSwitchEnabled);
        const saveBlockReasons = new Set([
          "auto_switch_persistence_failed",
          "disabled_by_env",
          "node_not_found",
          "node_version_unsupported",
          "viewer_not_found",
          "viewer_invalid",
          "bridge_unavailable",
          "duplicate_owner",
        ]);
        const writeUnavailable =
          data.autoSwitch.status === "error" &&
          saveBlockReasons.has(data.autoSwitch.reasonCode || "");
        const autoPersistedOk =
          !hasAutoFields ||
          (!writeUnavailable &&
            (patch.enabled === undefined || data.autoSwitch.enabled === patch.enabled) &&
            (patch.proactiveEarliestReset === undefined ||
              data.autoSwitch.proactiveEarliestReset === patch.proactiveEarliestReset) &&
            (patch.autoResumeMode === undefined ||
              (data.autoResumeMode === patch.autoResumeMode &&
                data.autoSwitch.autoResumeMode === patch.autoResumeMode)) &&
            (patch.autoResumeAfterSwitch === undefined ||
              data.autoSwitch.autoResumeAfterSwitch === patch.autoResumeAfterSwitch) &&
            (patch.lowQuotaThresholdPct === undefined ||
              data.autoSwitch.lowQuotaThresholdPct === patch.lowQuotaThresholdPct));
        const persistedOk =
          directPersistedOk &&
          seamlessPersistedOk &&
          remoteModePersistedOk &&
          mobileGuardPersistedOk &&
          remoteFullPersistedOk &&
          mobileReadyPersistedOk &&
          autoSwitchAccountPersistedOk &&
          autoPersistedOk;
        if (persistedOk) {
          this.overviewReqSeq += 1;
          let nextAccounts = this.overview.accounts;
          if (data.updatedAccountMobileReady) {
            nextAccounts = nextAccounts.map((acc) =>
              acc.accountId === data.updatedAccountMobileReady?.accountId
                ? { ...acc, mobileReady: data.updatedAccountMobileReady.mobileReady }
                : acc,
            );
          }
          if (data.updatedAccountAutoSwitch) {
            nextAccounts = nextAccounts.map((acc) =>
              acc.accountId === data.updatedAccountAutoSwitch?.accountId
                ? {
                    ...acc,
                    autoSwitchEnabled: data.updatedAccountAutoSwitch.autoSwitchEnabled,
                    ...(!acc.isActive && !data.updatedAccountAutoSwitch.autoSwitchEnabled
                      ? { switchGroup: "manual_only" as AgySwitchGroup }
                      : {}),
                  }
                : acc,
            );
          }
          this.overview = {
            ...this.overview,
            accounts: nextAccounts,
            autoSwitch: data.autoSwitch,
            ...(typeof data.directBackupQueryEnabled === "boolean"
              ? { directBackupQueryEnabled: data.directBackupQueryEnabled }
              : {}),
            ...(typeof data.seamlessReloadEnabled === "boolean"
              ? { seamlessReloadEnabled: data.seamlessReloadEnabled }
              : {}),
            ...(data.remoteClientMode ? { remoteClientMode: data.remoteClientMode } : {}),
            ...(typeof data.mobileRemoteGuardEnabled === "boolean"
              ? { mobileRemoteGuardEnabled: data.mobileRemoteGuardEnabled }
              : {}),
            ...(typeof data.remotePreferFullRestart === "boolean"
              ? { remotePreferFullRestart: data.remotePreferFullRestart }
              : {}),
          };
          shouldRefreshOverview =
            patch.directBackupQueryEnabled === true ||
            patch.autoSwitchAccountId !== undefined ||
            patch.mobileRemoteGuardEnabled !== undefined ||
            patch.mobileReadyAccountId !== undefined ||
            patch.lowQuotaThresholdPct !== undefined;
        }
        const okMsg =
          patch.autoSwitchAccountId !== undefined
            ? patch.autoSwitchEnabled
              ? t("autoQueueToastOn")
              : t("autoQueueToastOff")
            : patch.mobileReadyAccountId !== undefined
              ? t("agyToastMobileReadySaved")
              : t("agyToastAutoSaved");
        const errMsg =
          patch.mobileReadyAccountId !== undefined ? t("agyToastMobileReadyFailed") : t("agyToastAutoFailed");
        showToast(persistedOk ? okMsg : errMsg, !persistedOk);
      } else {
        showToast(
          patch.mobileReadyAccountId !== undefined ? t("agyToastMobileReadyFailed") : t("agyToastAutoFailed"),
          true,
        );
      }
    } catch {
      if (!this.disposed) showToast(t("agyToastAutoFailed"), true);
    } finally {
      this.autoSwitchSaving = false;
      if (!this.disposed) {
        this.onStateChange?.();
        this.render();
        if (shouldRefreshOverview) {
          void this.fetchOverview(true);
        }
      }
    }
  }

  private async switchAccount(accountId: string, confirmationId?: string, codexBusyConfirmed = false): Promise<void> {
    if (this.switchingAccountId) return;
    const targetAcc = this.overview?.accounts.find((a) => a.accountId === accountId);
    const targetEmail = targetAcc?.email || accountId;

    let busyAcked = codexBusyConfirmed;
    if (!busyAcked) {
      const preflightOk = await this.fetchOverview(true, { force: true });
      if (this.disposed) return;
      if (!preflightOk) {
        showToast(t("agyToastSwitchBlocked"), true);
        return;
      }
      if (this.overview?.codexBusy) {
        const proceed = await confirmDialog({
          title: t("agyCodexBusyConfirmTitle"),
          message: t("agyCodexBusyConfirmMsg", { email: targetEmail }),
          confirmLabel: t("agyConfirmSwitchBtn"),
          tone: "danger",
        });
        if (!proceed || this.disposed) return;
        busyAcked = true;
      }
      const freshTarget = this.overview?.accounts.find((a) => a.accountId === accountId) || targetAcc;
      if (
        this.overview?.mobileRemoteGuardEnabled === true &&
        freshTarget &&
        (freshTarget.remoteSupported === false || freshTarget.mobileReady !== true)
      ) {
        const proceedMobile = await confirmDialog({
          title: t("agyMobileGuardSwitchTitle"),
          message:
            freshTarget.remoteSupported === false
              ? t("agyMobileGuardEnterpriseMsg", { email: targetEmail })
              : t("agyMobileGuardSwitchMsg", { email: targetEmail }),
          confirmLabel: t("agyConfirmSwitchBtn"),
          tone: "danger",
        });
        if (!proceedMobile || this.disposed) return;
      }
    }

    this.switchingAccountId = accountId;
    this.render();
    let followUpConfirmId: string | null = null;
    try {
      const args: Record<string, string> = { accountId };
      if (confirmationId) args.confirmationId = confirmationId;
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.AGY_APP_SWITCH_ACCOUNT,
        arguments: args,
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgySwitchPayload>(res) : null;
      if (!data) {
        showToast(t("agyToastSwitchFailed"), true);
      } else if (data.status === "confirmation_required" && data.confirmationId) {
        followUpConfirmId = data.confirmationId;
      } else if (data.status === "restart_scheduled") {
        this.lastSwitchHandoff = {
          targetEmail: data.targetEmail || targetEmail,
          handoffUrl: isTrustedGoogleChooserUrl(data.handoffUrl)
            ? data.handoffUrl
            : buildFallbackChooserUrl(data.targetEmail || targetEmail),
          switchMode: data.switchMode ?? null,
        };
        const toastMsg =
          data.switchMode === "service_reload"
            ? t("agyToastSwitchSeamless")
            : data.fallbackReason === "remote_guard_full_restart"
              ? t("agyToastSwitchRemoteFullRestart")
              : data.fallbackReason === "cooldown"
                ? t("agyToastSwitchFallbackCooldown")
                : t("agyToastSwitchScheduled");
        showToast(toastMsg);
      } else if (data.status === "already_active") {
        showToast(t("agyToastSwitchAlready"));
      } else if (data.status === "blocked") {
        showToast(switchBlockReasonMessage(data.reason), true);
      } else {
        showToast(t("agyToastSwitchFailed"), true);
      }
    } catch {
      if (!this.disposed) showToast(t("agyToastSwitchFailed"), true);
    } finally {
      this.switchingAccountId = null;
      this.overviewReqSeq += 1;
      if (!this.disposed) {
        await this.fetchOverview(true, { force: true });
      }
    }

    if (followUpConfirmId && !this.disposed) {
      const ok = await confirmDialog({
        title: t("agyMissingCredConfirmTitle"),
        message: t("agyMissingCredConfirmMsg", { email: targetEmail }),
        confirmLabel: t("agyConfirmSwitchBtn"),
        tone: "danger",
      });
      if (ok && !this.disposed) {
        await this.switchAccount(accountId, followUpConfirmId, busyAcked);
      }
    }
  }

  public getCollapsedAlert(): {
    status: "low_no_standby" | "exhausted_no_standby";
    severity: "warn" | "err";
    h5: number | null;
    w7: number | null;
    thresholdPct: number;
    limitingWindow: "5h" | "weekly" | null;
    resetsAtIso: string | null;
    resumeWaitSec: number | null;
    secondaryPoolUsable: boolean;
    canOffload: boolean;
    offloading: boolean;
  } | null {
    const ov = this.overview;
    if (!ov || !ov.available || !ov.viewerAvailable) return null;
    if (ov.switchState?.status === "restart_pending") return null;
    const activeAcc = ov.accounts.find((a) => a.isActive) || null;
    if (!activeAcc) return null;
    if (
      ov.active?.email &&
      activeAcc.email &&
      ov.active.email.toLowerCase() !== activeAcc.email.toLowerCase()
    ) {
      return null;
    }
    const adv = ov.offloadAdvice;
    if (!adv || (adv.status !== "low_no_standby" && adv.status !== "exhausted_no_standby")) {
      return null;
    }
    // Guard against stale snapshot whose low/exhausted window already passed resetAtMs.
    const g = getGeminiPool(activeAcc);
    const nowMs = Date.now();
    const updatedMs =
      typeof activeAcc.quotaUpdatedAtMs === "number" && Number.isFinite(activeAcc.quotaUpdatedAtMs)
        ? activeAcc.quotaUpdatedAtMs
        : null;
    const isWindowStale = (win: AgyQuotaWindow | null | undefined): boolean => {
      if (!win) return false;
      if (typeof win.resetAtMs === "number" && Number.isFinite(win.resetAtMs)) {
        if (win.resetAtMs > nowMs) return false;
        return updatedMs === null || updatedMs < win.resetAtMs;
      }
      return Boolean(win.isResetPassed);
    };
    const threshold =
      typeof adv.thresholdPct === "number" && Number.isFinite(adv.thresholdPct)
        ? adv.thresholdPct
        : 10;
    const h5Raw = rawPct(adv.geminiFiveHourPct);
    const w7Raw = rawPct(adv.geminiWeeklyPct);
    const h5 = clampPct(h5Raw);
    const w7 = clampPct(w7Raw);
    const h5LowFresh = h5Raw !== null && h5Raw <= threshold && !isWindowStale(g?.fiveHour);
    const w7LowFresh = w7Raw !== null && w7Raw <= threshold && !isWindowStale(g?.weekly);
    if (!h5LowFresh && !w7LowFresh) return null;
    const isExhausted = (h5LowFresh && h5Raw <= 0) || (w7LowFresh && w7Raw <= 0);
    const limitingWindow: "5h" | "weekly" | null =
      adv.limitingWindow === "5h" || adv.limitingWindow === "weekly"
        ? adv.limitingWindow
        : w7LowFresh && (!h5LowFresh || (w7Raw !== null && h5Raw !== null && w7Raw <= h5Raw))
          ? "weekly"
          : h5LowFresh
            ? "5h"
            : null;
    const fallbackWin = limitingWindow === "weekly" ? g?.weekly : limitingWindow === "5h" ? g?.fiveHour : null;
    const isSafeResetMs = (val: unknown): val is number =>
      typeof val === "number" &&
      Number.isFinite(val) &&
      val > nowMs &&
      Math.abs(val) <= 8.64e15 &&
      !Number.isNaN(new Date(val).getTime());
    const fallbackResetMs = isSafeResetMs(fallbackWin?.resetAtMs) ? fallbackWin.resetAtMs : null;
    const resetsAtMs =
      adv.resetsAtMs === null
        ? null
        : isSafeResetMs(adv.resetsAtMs)
          ? adv.resetsAtMs
          : fallbackResetMs;
    const resetsAtIso =
      adv.resetsAtMs === null
        ? null
        : typeof adv.resetsAtIso === "string" && adv.resetsAtIso.trim()
          ? adv.resetsAtIso.trim()
          : resetsAtMs !== null
            ? new Date(resetsAtMs).toISOString()
            : null;
    const resumeWaitSec =
      adv.resetsAtMs === null
        ? null
        : typeof adv.resumeWaitSec === "number" && Number.isFinite(adv.resumeWaitSec) && adv.resumeWaitSec >= 30
          ? Math.round(adv.resumeWaitSec)
          : resetsAtMs !== null
            ? Math.max(30, Math.round((resetsAtMs - nowMs) / 1000) + 30)
            : null;
    return {
      status: isExhausted ? "exhausted_no_standby" : "low_no_standby",
      severity: isExhausted ? "err" : "warn",
      h5,
      w7,
      thresholdPct: threshold,
      limitingWindow,
      resetsAtIso,
      resumeWaitSec,
      secondaryPoolUsable: Boolean(adv.secondaryPoolUsable),
      canOffload: false,
      offloading: false,
    };
  }

  public getTopBarSummary(): {
    activeEmail: string | null;
    tierLabel: string | null;
    gemini5hPct: number | null;
    geminiWeeklyPct: number | null;
    autoBadge: { label: string; cls: string } | null;
    available: boolean;
  } {
    const ov = this.overview;
    if (!ov) {
      return { activeEmail: null, tierLabel: null, gemini5hPct: null, geminiWeeklyPct: null, autoBadge: null, available: true };
    }
    if (!ov.available || !ov.viewerAvailable) {
      return { activeEmail: null, tierLabel: null, gemini5hPct: null, geminiWeeklyPct: null, autoBadge: null, available: false };
    }
    const activeAcc = ov.accounts.find((a) => a.isActive) || null;
    const g = activeAcc ? getGeminiPool(activeAcc) : null;
    const autoBadge = ov.autoSwitch && ov.autoSwitch.enabled ? autoStatusMeta(ov.autoSwitch) : null;
    return {
      activeEmail: ov.active?.email || activeAcc?.email || null,
      tierLabel: activeAcc?.tierLabel || null,
      gemini5hPct: clampPct(g?.fiveHour?.remainingPct),
      geminiWeeklyPct: clampPct(g?.weekly?.remainingPct),
      autoBadge,
      available: true,
    };
  }

  public render(force = false): void {
    const el = this.hostEl;
    if (!el || this.disposed) return;
    const html = this.buildHtml();
    if (!force && html === this.lastHtml) return;
    const prevScrollTop = el.scrollTop;
    const activeInput =
      document.activeElement instanceof HTMLInputElement &&
      el.contains(document.activeElement) &&
      document.activeElement.hasAttribute("data-agy-buffer-input")
        ? document.activeElement
        : null;
    const savedInputValue = activeInput ? activeInput.value : null;
    const savedSelStart = activeInput ? activeInput.selectionStart : null;
    const savedSelEnd = activeInput ? activeInput.selectionEnd : null;
    this.lastHtml = html;
    el.innerHTML = html;
    if (prevScrollTop > 0) {
      el.scrollTop = prevScrollTop;
    }
    if (savedInputValue !== null) {
      const nextInput = el.querySelector<HTMLInputElement>("[data-agy-buffer-input]");
      if (nextInput && !nextInput.disabled) {
        nextInput.value = savedInputValue;
        nextInput.focus({ preventScroll: true });
        if (savedSelStart !== null && savedSelEnd !== null) {
          try {
            nextInput.setSelectionRange(savedSelStart, savedSelEnd);
          } catch {
            // Number inputs may disallow selectionRange on some engines.
          }
        }
      }
    }
  }

  private buildHtml(): string {
    const isWide = this.surface === "dashboard";
    const ov = this.overview;

    if (this.loading && !ov) {
      return `<div class="agy-root ${isWide ? "is-wide" : ""}">
        <div class="agy-unavail-box"><span class="muted">${escapeHtml(t("agyRefreshing"))}</span></div>
      </div>`;
    }

    if (!ov) {
      return `<div class="agy-root ${isWide ? "is-wide" : ""}">
        <div class="agy-banner is-err">
          <div class="agy-banner-title">${escapeHtml(t("agyTitle"))}</div>
          <div class="agy-banner-desc">${escapeHtml(t("agyLoadError"))}</div>
          <div class="agy-banner-actions">
            <button type="button" class="btn btn-subtle" data-agy-action="retry">${ICONS.refresh}<span>${escapeHtml(t("agyRetryBtn"))}</span></button>
          </div>
        </div>
      </div>`;
    }

    if (!ov.available || !ov.viewerAvailable) {
      const reason = ov.unavailableReason || ov.viewerError;
      return `<div class="agy-root ${isWide ? "is-wide" : ""}">
        <div class="agy-unavail-box">
          <div class="agy-head-title">${escapeHtml(t("agyUnavailableTitle"))}</div>
          <div class="agy-banner-desc">${escapeHtml(unavailableMessage(reason))}</div>
          <div class="agy-banner-actions">
            <button type="button" class="btn btn-subtle" data-agy-action="retry" ${this.refreshingAll ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("agyRetryBtn"))}</span></button>
          </div>
        </div>
      </div>`;
    }

    const bannerHtml = this.buildSwitchBannerHtml(ov);
    const offloadHtml = this.buildOffloadAdviceHtml(ov);
    const autoHtml = ov.autoSwitch ? this.buildAutoSwitchHtml(ov.autoSwitch, ov) : "";
    const warmupHtml = ov.warmup ? this.buildWarmupCardHtml(ov.warmup) : "";
    const bufferPct = typeof ov.autoSwitch?.lowQuotaThresholdPct === "number" ? ov.autoSwitch.lowQuotaThresholdPct : 10;
    const sorted = sortAccounts(ov.accounts, bufferPct);
    let standbySeq = 0;
    const cardsHtml = sorted.length
      ? `<div class="agy-grid">${sorted
          .map((acc) => {
            const unavailable = !acc.isActive && (!acc.switchable || acc.switchGroup === "unavailable");
            const isManualOnly = !acc.isActive && (acc.switchGroup === "manual_only" || acc.autoSwitchEnabled === false);
            const order = acc.isActive || unavailable || isManualOnly ? null : ++standbySeq;
            return this.buildAccountCardHtml(acc, ov, order, unavailable);
          })
          .join("")}</div>`
      : `<div class="agy-unavail-box"><span class="muted">${escapeHtml(t("agyEmptyAccounts"))}</span></div>`;

    return `<div class="agy-root ${isWide ? "is-wide" : ""}">
      <div class="agy-head">
        <div class="agy-head-left">
          <div class="agy-head-title-row">
            <span class="agy-head-title">${escapeHtml(t("agyTitle"))}</span>
            <span class="agy-pill is-accent mono tabular">${ov.accounts.length}</span>
            ${ov.codexBusy ? `<span class="agy-pill is-warn">${escapeHtml(t("agyAutoStatusCodexBusy"))}</span>` : ""}
          </div>
        </div>
        <div class="agy-card-actions">
          <button type="button" class="btn btn-subtle" data-agy-action="toggle-add-guide">${escapeHtml(t("agyAddBtn"))}</button>
          <button type="button" class="btn btn-subtle" data-agy-action="refresh-all" ${this.refreshingAll ? "disabled" : ""}>
            ${ICONS.refresh}<span>${escapeHtml(this.refreshingAll ? t("agyRefreshing") : t("agyRefreshAll"))}</span>
          </button>
        </div>
      </div>
      ${this.buildAddGuideBannerHtml()}
      ${bannerHtml}
      ${offloadHtml}
      ${autoHtml}
      ${warmupHtml}
      ${cardsHtml}
    </div>`;
  }

  private buildAddGuideBannerHtml(): string {
    if (!this.showAddGuide && this.oauthLogin?.status !== "pending") {
      return "";
    }
    const oa = this.oauthLogin;
    if (oa?.status === "pending" && isTrustedGoogleOAuthUrl(oa.authUrl)) {
      return `<div class="agy-banner is-info" role="status">
        <div class="agy-banner-title">${escapeHtml(t("agyOAuthPendingTitle"))}</div>
        <div class="agy-banner-desc">${escapeHtml(t("agyOAuthPendingDesc"))}</div>
        <div class="agy-banner-actions">
          <button type="button" class="btn btn-primary" data-agy-action="open-oauth-url" data-agy-url="${escapeHtml(oa.authUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("agyOAuthReopenBtn"))}</span></button>
          <button type="button" class="btn btn-subtle" data-agy-action="copy-oauth-url" data-agy-url="${escapeHtml(oa.authUrl)}">${ICONS.copy}<span>${escapeHtml(t("agyOAuthCopyUrlBtn"))}</span></button>
          <button type="button" class="btn btn-subtle" data-agy-action="cancel-oauth-login" ${this.oauthBusy ? "disabled" : ""}>${escapeHtml(t("agyOAuthCancelBtn"))}</button>
        </div>
      </div>`;
    }
    const errText =
      oa && (oa.status === "failed" || oa.status === "expired")
        ? oauthLoginReasonMessage(oa.reason)
        : "";
    return `<div class="agy-banner ${errText ? "is-warn" : "is-info"}" role="status">
      <div class="agy-banner-title">${escapeHtml(t("agyAddGuideTitle"))}</div>
      <div class="agy-banner-desc">${escapeHtml(t("agyAddGuideDesc"))}</div>
      ${errText ? `<div class="agy-banner-desc" style="color: var(--fg-err);">${escapeHtml(errText)}</div>` : ""}
      <div class="agy-banner-actions">
        <button type="button" class="btn btn-primary" data-agy-action="start-oauth-login" ${this.oauthBusy ? "disabled" : ""}>${ICONS.externalLink}<span>${escapeHtml(this.oauthBusy ? t("agyOAuthStarting") : t("agyAddGuideOpenGoogle"))}</span></button>
        <button type="button" class="btn btn-subtle" data-agy-action="detect-desktop-account" ${this.refreshingAll ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("agyAddGuideDetectDesktop"))}</span></button>
        <button type="button" class="btn btn-subtle" data-agy-action="toggle-add-guide">${escapeHtml(t("agyAddGuideDone"))}</button>
      </div>
    </div>`;
  }

  private buildOffloadAdviceHtml(ov: AgyOverviewPayload): string {
    const adv = ov.offloadAdvice;
    if (!adv || (adv.status !== "low_no_standby" && adv.status !== "exhausted_no_standby")) {
      return "";
    }
    const isExhausted = adv.status === "exhausted_no_standby";
    const h5 = clampPct(adv.geminiFiveHourPct);
    const w7 = clampPct(adv.geminiWeeklyPct);
    const title = isExhausted ? t("agyOffloadExhaustedTitle") : t("agyOffloadLowTitle");
    const desc = t("agyOffloadDesc", {
      h5: h5 === null ? "—" : `${h5}%`,
      w7: w7 === null ? "—" : `${w7}%`,
    });
    const secondaryTip = adv.secondaryPoolUsable
      ? `<div class="agy-banner-desc">${escapeHtml(t("agyOffloadSecondaryHint"))}</div>`
      : "";
    return `<div class="agy-banner ${isExhausted ? "is-err" : "is-warn"}" role="status">
      <div class="agy-banner-title">${escapeHtml(title)}</div>
      <div class="agy-banner-desc">${escapeHtml(desc)}</div>
      ${secondaryTip}
    </div>`;
  }

  private buildSwitchBannerHtml(ov: AgyOverviewPayload): string {
    const sw = ov.switchState;
    if (sw.status === "failed") {
      const rollbackNote =
        sw.rollback === "reported_restored"
          ? t("agyBannerRollbackRestored")
          : sw.rollback === "unconfirmed"
            ? t("agyBannerRollbackUnconfirmed")
            : "";
      const desc =
        sw.messageCode === "switch_wrong_account"
          ? rollbackNote
            ? `${t("agyBannerWrongAccount")} ${rollbackNote}`
            : t("agyBannerWrongAccount")
          : sw.messageCode === "switch_verify_timeout"
            ? rollbackNote
              ? `${t("agyBannerVerifyTimeout")} ${rollbackNote}`
              : t("agyBannerVerifyTimeout")
            : rollbackNote || t("agyBannerFailedGeneric");
      return `<div class="agy-banner is-err" role="status">
        <div class="agy-banner-title">${escapeHtml(t("agyBannerFailedTitle"))}</div>
        <div class="agy-banner-desc">${escapeHtml(desc)}</div>
        <div class="agy-banner-actions">
          <button type="button" class="btn btn-subtle" data-agy-action="dismiss-switch-banner" ${this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyDismissBannerBtn"))}</button>
        </div>
      </div>`;
    }
    if (sw.status === "restart_pending" || this.lastSwitchHandoff) {
      const targetEmail = sw.targetEmail || this.lastSwitchHandoff?.targetEmail || "";
      const chooserUrl = this.lastSwitchHandoff?.handoffUrl || buildFallbackChooserUrl(targetEmail);
      const isSeamless = (sw.switchMode || this.lastSwitchHandoff?.switchMode) === "service_reload";
      const remoteMode: AgyRemoteClientMode = ov.remoteClientMode || "mobile_app";
      const targetAcc = ov.accounts.find((a) => a.email.toLowerCase() === targetEmail.toLowerCase()) || null;
      const targetNotRemoteSupported = targetAcc?.remoteSupported === false;
      const targetNotMobileReady = Boolean(targetAcc && !targetNotRemoteSupported && targetAcc.mobileReady !== true);
      if (remoteMode === "desktop_only") {
        return `<div class="agy-banner is-info" role="status">
          <div class="agy-banner-title">${escapeHtml(t("agyBannerRestartPendingTitle", { email: targetEmail }))}</div>
          <div class="agy-banner-desc">${escapeHtml(isSeamless ? t("agyBannerSeamlessPendingDesc") : t("agyBannerRestartPendingDesktopDesc"))}</div>
        </div>`;
      }
      if (remoteMode === "mobile_app") {
        const warnLine = targetNotRemoteSupported
          ? `<div class="agy-banner-desc" style="color:var(--fg-err);">${escapeHtml(t("agyBannerTargetEnterpriseWarn"))}</div>`
          : targetNotMobileReady
            ? `<div class="agy-banner-desc" style="color:var(--fg-warn);">${escapeHtml(t("agyBannerTargetNotMobileReadyWarn"))}</div>`
            : "";
        return `<div class="agy-banner is-info" role="status">
          <div class="agy-banner-title">${escapeHtml(t("agyBannerRestartPendingTitle", { email: targetEmail }))}</div>
          <div class="agy-banner-desc">${escapeHtml(isSeamless ? t("agyBannerSeamlessPendingMobileDesc") : t("agyBannerRestartPendingMobileDesc"))}</div>
          ${warnLine}
          <div class="agy-banner-actions">
            ${targetEmail ? `<button type="button" class="btn btn-primary" data-agy-action="copy-email" data-agy-email="${escapeHtml(targetEmail)}">${ICONS.copy}<span>${escapeHtml(t("agyCopyEmail"))}</span></button>` : ""}
            ${chooserUrl ? `<button type="button" class="btn btn-subtle" data-agy-action="open-chooser" data-agy-url="${escapeHtml(chooserUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("agyOpenWebChooserSubtle"))}</span></button>` : ""}
          </div>
          <div class="agy-banner-desc">${escapeHtml(t("agyMobileAppManualTip"))}</div>
        </div>`;
      }
      return `<div class="agy-banner is-info" role="status">
        <div class="agy-banner-title">${escapeHtml(t("agyBannerRestartPendingTitle", { email: targetEmail }))}</div>
        <div class="agy-banner-desc">${escapeHtml(isSeamless ? t("agyBannerSeamlessPendingDesc") : t("agyBannerRestartPendingDesc"))}</div>
        <div class="agy-banner-actions">
          ${chooserUrl ? `<button type="button" class="btn btn-primary" data-agy-action="open-chooser" data-agy-url="${escapeHtml(chooserUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("agyOpenGoogleChooser"))}</span></button>` : ""}
          ${targetEmail ? `<button type="button" class="btn btn-subtle" data-agy-action="copy-email" data-agy-email="${escapeHtml(targetEmail)}">${ICONS.copy}<span>${escapeHtml(t("agyCopyEmail"))}</span></button>` : ""}
        </div>
        <div class="agy-banner-desc">${escapeHtml(t("agyMobileManualTip"))}</div>
      </div>`;
    }
    if (
      sw.status === "verified" &&
      sw.targetEmail &&
      ov.active?.email &&
      sw.targetEmail.toLowerCase() === ov.active.email.toLowerCase()
    ) {
      const isSeamless = sw.switchMode === "service_reload";
      const lastResume = ov.autoSwitch?.lastAutoResume;
      const inPlaceFresh =
        typeof lastResume?.atMs === "number" && Math.abs(Date.now() - lastResume.atMs) <= 15 * 60 * 1000;
      const inPlaceNotified =
        lastResume?.status === "notified" &&
        inPlaceFresh &&
        lastResume.targetEmail?.toLowerCase() === sw.targetEmail.toLowerCase();
      const descText = inPlaceNotified
        ? t("agyBannerVerifiedInPlaceDesc")
        : isSeamless
          ? t("agyBannerVerifiedSeamlessDesc")
          : t("agyBannerVerifiedDesc");
      return `<div class="agy-banner is-ok" role="status">
        <div class="agy-banner-title">${escapeHtml(t("agyBannerVerifiedTitle", { email: sw.targetEmail }))}</div>
        <div class="agy-banner-desc">${escapeHtml(descText)}</div>
        <div class="agy-banner-actions">
          <button type="button" class="btn btn-subtle" data-agy-action="dismiss-switch-banner" ${this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyDismissBannerBtn"))}</button>
        </div>
      </div>`;
    }
    return "";
  }

  private buildAutoSwitchHtml(auto: AgyAutoSwitchState, ov: AgyOverviewPayload): string {
    const status = autoStatusMeta(auto);
    const metaLines: string[] = [];
    const reasonBanner = (code: string | null): { tone: "warn" | "err" | "info"; text: string } | null => {
      switch (code) {
        case "viewer_auto_switch_enabled":
          return { tone: "warn", text: t("agyAutoYieldBanner") };
        case "deferred_codex_busy":
          return { tone: "warn", text: t("agyAutoCodexBusyBanner") };
        case "candidate_quota_stale":
          return { tone: "warn", text: t("agyAutoReasonStale") };
        case "active_account_missing_credential":
          return { tone: "err", text: t("agyAutoReasonMissingCred") };
        case "active_host_unavailable":
          return { tone: "warn", text: t("agyAutoReasonHostUnavail") };
        case "language_server_unavailable":
          return { tone: "warn", text: t("agyAutoReasonLsUnavail") };
        case "generation_in_progress":
          return { tone: "info", text: t("agyAutoReasonGenInProgress") };
        case "idle_required":
          return { tone: "info", text: t("agyAutoReasonIdleRequired") };
        case "idle_unverified":
          return { tone: "warn", text: t("agyAutoReasonIdleUnverified") };
        case "quota_block_unconfirmed":
          return { tone: "info", text: t("agyAutoReasonUnconfirmed") };
        case "low_quota_buffer":
          return { tone: "info", text: t("agyAutoReasonBuffer") };
        case "no_mobile_ready_candidates":
          return { tone: "warn", text: t("agyAutoReasonNoMobileReady") };
        case "only_tail_fallback":
          return { tone: "warn", text: t("agyAutoReasonTailOnly") };
        case "auto_switch_persistence_failed":
          return { tone: "err", text: t("agyAutoReasonPersistFailed") };
        default:
          return null;
      }
    };
    const banner = reasonBanner(auto.reasonCode);
    const alertBannerHtml = banner ? `<div class="agy-banner is-${banner.tone}">${escapeHtml(banner.text)}</div>` : "";
    if (auto.nextCandidate) {
      const candAcc = ov.accounts.find(
        (a) =>
          a.accountId === auto.nextCandidate?.accountId ||
          a.email.toLowerCase() === auto.nextCandidate?.email.toLowerCase(),
      );
      const candConf = candAcc ? getAccountQuotaConfidence(candAcc) : null;
      const candConfBadge = candConf
        ? ` <span class="agy-pill ${candConf.cls}" title="${escapeHtml(candConf.tip)}">${escapeHtml(candConf.label)}</span>`
        : "";
      metaLines.push(
        `<div>${escapeHtml(t("agyAutoNextCandidate", { email: auto.nextCandidate.email, reason: selectionReasonText(auto.nextCandidate.selectionReason) }))}${candConfBadge}</div>`,
      );
    } else if (auto.enabled && auto.reasonCode !== "viewer_auto_switch_enabled") {
      metaLines.push(`<div>${escapeHtml(t("agyAutoNoNormalCandidate"))}</div>`);
    }
    if (auto.upcomingReset && typeof auto.upcomingReset.weeklyResetAtMs === "number") {
      const diffMs = Math.max(0, auto.upcomingReset.weeklyResetAtMs - Date.now());
      metaLines.push(
        `<div>${escapeHtml(t("agyAutoUpcomingReset", { email: auto.upcomingReset.email, time: formatDurationShort(diffMs) }))}</div>`,
      );
    }
    if (auto.fallbackCandidate) {
      const fbPct = formatAgyPct(auto.fallbackCandidate.weeklyRemainingPct);
      metaLines.push(
        `<div>${escapeHtml(t("agyAutoFallbackCandidate", { email: auto.fallbackCandidate.email, pct: fbPct }))}</div>`,
      );
    }
    if (auto.status === "cooldown" && typeof auto.cooldownUntilMs === "number") {
      metaLines.push(`<div>${escapeHtml(t("agyAutoCooldownUntil", { time: formatClockTime(auto.cooldownUntilMs / 1000) }))}</div>`);
    }
    if (auto.lastEvent) {
      metaLines.push(
        `<div>${escapeHtml(t("agyAutoLastEvent", { target: auto.lastEvent.targetEmail || "—", outcome: eventOutcomeText(auto.lastEvent.outcome), age: formatUpdatedAge(auto.lastEvent.atMs) }))}</div>`,
      );
    }
    if (auto.lastAutoResume) {
      const lr = auto.lastAutoResume;
      const age = formatUpdatedAge(lr.atMs);
      const resumeKey =
        lr.status === "dispatched"
          ? "agyAutoResumeLastDispatched"
          : lr.status === "notified"
            ? "agyAutoResumeLastNotified"
            : lr.status === "failed"
              ? "agyAutoResumeLastFailed"
              : "agyAutoResumeLastSkipped";
      metaLines.push(
        `<div>${escapeHtml(t(resumeKey, { target: lr.targetEmail || "—", reason: lr.reason || lr.status, age }))}</div>`,
      );
    }

    const bufferPctNum =
      typeof auto.lowQuotaThresholdPct === "number" && Number.isFinite(auto.lowQuotaThresholdPct)
        ? Math.max(0, Math.min(50, auto.lowQuotaThresholdPct))
        : 10;
    const drainMode = bufferPctNum <= 0;
    const bufferPct = formatThresholdPct(auto.lowQuotaThresholdPct, 10);
    const bufferChipHtml = drainMode
      ? `<span class="agy-pill is-accent">${escapeHtml(t("autoBufferDrainChip"))}</span>`
      : `<span class="agy-pill is-info mono tabular">${escapeHtml(t("agyAutoBufferChip", { pct: bufferPct }))}</span>`;
    const shortCand = auto.nextCandidate?.email ? auto.nextCandidate.email.split("@")[0] || auto.nextCandidate.email : null;
    const seamlessEnabled = ov.seamlessReloadEnabled !== false;
    const remoteClientMode: AgyRemoteClientMode = ov.remoteClientMode || "mobile_app";
    const mobileGuardEnabled = ov.mobileRemoteGuardEnabled === true;
    const remotePreferFullRestart = ov.remotePreferFullRestart === true;
    const autoResumeMode: AgyAutoResumeMode =
      auto.autoResumeMode || (auto.autoResumeAfterSwitch === false ? "off" : "structured_handoff");
    const autoResumeDescKey =
      autoResumeMode === "notify_in_place"
        ? "agyAutoResumeModeNotifyDesc"
        : autoResumeMode === "structured_handoff"
          ? "agyAutoResumeModeHandoffDesc"
          : "agyAutoResumeModeOffDesc";
    const seamlessOverriddenByRemote = seamlessEnabled && mobileGuardEnabled && remotePreferFullRestart;
    const summaryChips: string[] = [bufferChipHtml];
    if (mobileGuardEnabled) {
      summaryChips.push(`<span class="agy-pill is-info">${escapeHtml(t("agyMobileGuardChip"))}</span>`);
    }
    if (seamlessEnabled && !seamlessOverriddenByRemote) {
      summaryChips.push(`<span class="agy-pill is-ok">${escapeHtml(t("agySeamlessReloadChip"))}</span>`);
    }
    if (auto.enabled && autoResumeMode === "structured_handoff") {
      summaryChips.push(`<span class="agy-pill is-ok">${escapeHtml(t("agyAutoResumeChip"))}</span>`);
    } else if (auto.enabled && autoResumeMode === "notify_in_place") {
      summaryChips.push(`<span class="agy-pill is-info">${escapeHtml(t("agyAutoResumeChipNotify"))}</span>`);
    }
    if (auto.enabled && auto.proactiveEarliestReset && !drainMode) {
      summaryChips.push(`<span class="agy-pill is-warn">${escapeHtml(t("agyAutoProactiveChip"))}</span>`);
    }
    if (shortCand) {
      summaryChips.push(
        `<span class="agy-pill is-accent" title="${escapeHtml(auto.nextCandidate?.email || "")}">${escapeHtml(t("agyAutoNextShort", { name: shortCand }))}</span>`,
      );
    } else if (auto.fallbackCandidate) {
      summaryChips.push(
        `<span class="agy-pill is-warn" title="${escapeHtml(auto.fallbackCandidate.email)}">${escapeHtml(t("agyTailFallbackBadge"))}</span>`,
      );
    }

    const advancedHtml = this.showAdvanced
      ? `<div class="agy-adv-panel">
          <div class="agy-toggle-desc">${escapeHtml(drainMode ? t("agyAutoEnableDescDrain") : t("agyAutoEnableDesc", { pct: bufferPct }))}</div>
          ${summaryChips.length ? `<div class="agy-auto-chips" style="padding-top:2px;">${summaryChips.join("")}</div>` : ""}
          <div class="agy-toggle-row ${auto.enabled && !drainMode ? "" : "is-disabled"}">
            <div class="agy-toggle-text">
              <span class="agy-toggle-label">${escapeHtml(t("agyAutoProactiveLabel"))}</span>
              <span class="agy-toggle-desc">${escapeHtml(drainMode ? t("agyAutoProactiveDrainNote") : t("agyAutoProactiveDesc"))}</span>
            </div>
            <button type="button" class="agy-switch" role="switch" aria-checked="${auto.proactiveEarliestReset && !drainMode}" aria-label="${escapeHtml(t("agyAutoProactiveLabel"))}" data-agy-action="toggle-proactive" ${!auto.enabled || drainMode || this.autoSwitchSaving ? "disabled" : ""}>
              <span class="agy-switch-thumb"></span>
            </button>
          </div>
          <div class="agy-toggle-row ${auto.enabled ? "" : "is-disabled"}">
            <div class="agy-toggle-text">
              <span class="agy-toggle-label">${escapeHtml(t("agyAutoBufferLabel"))}</span>
              <span class="agy-toggle-desc">${escapeHtml(t("agyAutoBufferDesc"))}</span>
              ${auto.enabled && drainMode ? `<span class="agy-toggle-desc" style="color:var(--fg-warn);">${escapeHtml(t("agyAutoBufferZeroHint"))}</span>` : ""}
            </div>
            <div class="agy-buffer-controls">
              <input type="number" min="0" max="50" step="any" class="agy-buffer-input" data-agy-buffer-input value="${bufferPct}" ${!auto.enabled || this.autoSwitchSaving ? "disabled" : ""} />
              <span class="agy-buffer-unit">%</span>
              <button type="button" class="btn btn-subtle agy-buffer-save" data-agy-action="save-buffer" ${!auto.enabled || this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyAutoBufferSave"))}</button>
            </div>
          </div>
          <div class="agy-exhausted-row ${auto.enabled ? "" : "is-disabled"}">
            <div class="agy-toggle-text">
              <div class="agy-toggle-label-row">
                <span class="agy-toggle-label">${escapeHtml(t("agyAutoResumeLabel"))}</span>
                <span class="agy-pill ${autoResumeMode === "notify_in_place" ? "is-info" : autoResumeMode === "structured_handoff" ? "is-ok" : ""}">${escapeHtml(t("agyAutoResumeBadge"))}</span>
              </div>
              <span class="agy-toggle-desc">${escapeHtml(t(autoResumeDescKey))}</span>
            </div>
            <div class="agy-seg is-3col" role="group" aria-label="${escapeHtml(t("agyAutoResumeLabel"))}">
              <button type="button" class="agy-seg-btn ${autoResumeMode === "notify_in_place" ? "is-active" : ""}" data-agy-action="set-auto-resume-mode" data-resume-mode="notify_in_place" ${!auto.enabled || this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyAutoResumeModeNotify"))}</button>
              <button type="button" class="agy-seg-btn ${autoResumeMode === "structured_handoff" ? "is-active" : ""}" data-agy-action="set-auto-resume-mode" data-resume-mode="structured_handoff" ${!auto.enabled || this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyAutoResumeModeHandoff"))}</button>
              <button type="button" class="agy-seg-btn ${autoResumeMode === "off" ? "is-active" : ""}" data-agy-action="set-auto-resume-mode" data-resume-mode="off" ${!auto.enabled || this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyAutoResumeModeOff"))}</button>
            </div>
          </div>
          <div class="agy-toggle-row">
            <div class="agy-toggle-text">
              <div class="agy-toggle-label-row">
                <span class="agy-toggle-label">${escapeHtml(t("agySeamlessReloadLabel"))}</span>
                <span class="agy-pill ${seamlessOverriddenByRemote ? "is-warn" : "is-ok"}">${escapeHtml(seamlessOverriddenByRemote ? t("agySeamlessOverriddenBadge") : t("agySeamlessReloadBadge"))}</span>
              </div>
              <span class="agy-toggle-desc">${escapeHtml(t("agySeamlessReloadDesc"))}</span>
            </div>
            <button type="button" class="agy-switch" role="switch" aria-checked="${seamlessEnabled}" aria-label="${escapeHtml(t("agySeamlessReloadLabel"))}" data-agy-action="toggle-seamless-reload" ${this.autoSwitchSaving ? "disabled" : ""}>
              <span class="agy-switch-thumb"></span>
            </button>
          </div>
          <div class="agy-exhausted-row">
            <div class="agy-toggle-text">
              <span class="agy-toggle-label">${escapeHtml(t("agyRemoteModeLabel"))}</span>
              <span class="agy-toggle-desc">${escapeHtml(t("agyRemoteModeDesc"))}</span>
            </div>
            <div class="agy-seg is-3col" role="group" aria-label="${escapeHtml(t("agyRemoteModeLabel"))}">
              <button type="button" class="agy-seg-btn ${remoteClientMode === "desktop_only" ? "is-active" : ""}" data-agy-action="set-remote-client-mode" data-remote-mode="desktop_only" ${this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyRemoteModeDesktop"))}</button>
              <button type="button" class="agy-seg-btn ${remoteClientMode === "web" ? "is-active" : ""}" data-agy-action="set-remote-client-mode" data-remote-mode="web" ${this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyRemoteModeWeb"))}</button>
              <button type="button" class="agy-seg-btn ${remoteClientMode === "mobile_app" ? "is-active" : ""}" data-agy-action="set-remote-client-mode" data-remote-mode="mobile_app" ${this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(t("agyRemoteModeMobileApp"))}</button>
            </div>
          </div>
          <div class="agy-toggle-row">
            <div class="agy-toggle-text">
              <div class="agy-toggle-label-row">
                <span class="agy-toggle-label">${escapeHtml(t("agyMobileGuardLabel"))}</span>
                <span class="agy-pill is-info">${escapeHtml(t("agyMobileGuardBadge"))}</span>
              </div>
              <span class="agy-toggle-desc">${escapeHtml(t("agyMobileGuardDesc"))}</span>
            </div>
            <button type="button" class="agy-switch" role="switch" aria-checked="${mobileGuardEnabled}" aria-label="${escapeHtml(t("agyMobileGuardLabel"))}" data-agy-action="toggle-mobile-guard" ${this.autoSwitchSaving ? "disabled" : ""}>
              <span class="agy-switch-thumb"></span>
            </button>
          </div>
          <div class="agy-toggle-row ${mobileGuardEnabled ? "" : "is-disabled"}">
            <div class="agy-toggle-text">
              <span class="agy-toggle-label">${escapeHtml(t("agyRemoteFullRestartLabel"))}</span>
              <span class="agy-toggle-desc">${escapeHtml(t("agyRemoteFullRestartDesc"))}</span>
            </div>
            <button type="button" class="agy-switch" role="switch" aria-checked="${remotePreferFullRestart}" aria-label="${escapeHtml(t("agyRemoteFullRestartLabel"))}" data-agy-action="toggle-remote-full-restart" ${!mobileGuardEnabled || this.autoSwitchSaving ? "disabled" : ""}>
              <span class="agy-switch-thumb"></span>
            </button>
          </div>
          <div class="agy-toggle-row">
            <div class="agy-toggle-text">
              <div class="agy-toggle-label-row">
                <span class="agy-toggle-label">${escapeHtml(t("agyDirectQueryLabel"))}</span>
                <span class="agy-pill is-warn">${escapeHtml(t("agyRiskBadge"))}</span>
              </div>
              <span class="agy-toggle-desc">${escapeHtml(t("agyDirectQueryDesc"))}</span>
            </div>
            <button type="button" class="agy-switch" role="switch" aria-checked="${ov.directBackupQueryEnabled}" aria-label="${escapeHtml(t("agyDirectQueryLabel"))}" data-agy-action="toggle-direct-query" ${this.autoSwitchSaving ? "disabled" : ""}>
              <span class="agy-switch-thumb"></span>
            </button>
          </div>
          ${metaLines.length ? `<div class="agy-auto-meta">${metaLines.join("")}</div>` : ""}
          <div class="agy-meta-foot">${escapeHtml(t("agyFooterMetaNote", { source: sourceLabel(ov.active?.source || "none") }))}</div>
        </div>`
      : "";

    return `<section class="agy-auto-card">
      <div class="agy-auto-head">
        <div class="agy-auto-head-left">
          <span class="agy-auto-title">${ICONS.bolt}<span>${escapeHtml(t("agyAutoTitle"))}</span></span>
          <span class="agy-pill ${status.cls}">${escapeHtml(status.label)}</span>
          ${mobileGuardEnabled ? `<span class="agy-pill is-info">${escapeHtml(t("agyMobileGuardChip"))}</span>` : ""}
          ${bufferChipHtml}
        </div>
        <div class="agy-auto-head-right">
          <button type="button" class="agy-adv-btn ${this.showAdvanced ? "is-open" : ""}" data-agy-action="toggle-advanced" aria-expanded="${this.showAdvanced}">
            <span>${escapeHtml(this.showAdvanced ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
            <span aria-hidden="true">${this.showAdvanced ? "▴" : "▾"}</span>
          </button>
          <button type="button" class="agy-switch" role="switch" aria-checked="${auto.enabled}" aria-label="${escapeHtml(t("agyAutoEnableLabel"))}" data-agy-action="toggle-auto" ${this.autoSwitchSaving ? "disabled" : ""}>
            <span class="agy-switch-thumb"></span>
          </button>
        </div>
      </div>
      ${alertBannerHtml}
      ${advancedHtml}
    </section>`;
  }

  private buildWarmupCardHtml(warmup: AgyWarmupStatus): string {
    const saved = {
      enabled: Boolean(warmup.config?.enabled),
      times: Array.isArray(warmup.config?.times) && warmup.config.times.length ? warmup.config.times : ["08:00"],
    };
    const draft = this.warmupDraft || saved;
    const slots = draft.times.length ? draft.times : ["08:00"];
    const busy = Boolean(this.warmupSaving || this.warmupRunning || warmup.running);
    const ext = warmup.external_schedules || null;
    const extRedundant = Boolean(ext?.warmup_redundant);
    const summarySlots = saved.times.length <= 2 ? saved.times.join(" · ") : `${saved.times[0]} +${saved.times.length - 1}`;

    const metaLines: string[] = [];
    const osSync = warmup.os_sync;
    if (!saved.enabled) {
      metaLines.push(`<div>${escapeHtml(t("codexWarmupOsDisabled"))}</div>`);
    } else if (osSync?.error) {
      metaLines.push(`<div>${escapeHtml(t("codexWarmupOsErr", { err: osSync.error }))}</div>`);
    } else if (osSync?.mode === "windows_schtasks") {
      metaLines.push(`<div>${escapeHtml(t("codexWarmupOsSynced", { n: osSync.tasks?.length ?? saved.times.length }))}</div>`);
    } else {
      metaLines.push(`<div>${escapeHtml(t("codexWarmupOsFallback"))}</div>`);
    }
    const pendingPostReset = saved.enabled ? warmup.pending_post_reset || null : null;
    if (pendingPostReset && pendingPostReset.target_hhmm) {
      metaLines.push(
        `<div>${escapeHtml(t("agyWarmupPendingPostReset", { time: pendingPostReset.target_hhmm, slot: pendingPostReset.source_slot || "reset" }))}</div>`,
      );
    }
    if (warmup.last_run?.ran_at) {
      const lr = warmup.last_run;
      const age = formatRelativeAge(lr.ran_at) || "0s";
      const emailPart = lr.account_email ? ` · ${lr.account_email}` : "";
      if (lr.status === "ok") {
        metaLines.push(`<div>${escapeHtml(t("agyWarmupLastRunOk", { slot: lr.slot, age, email: emailPart }))}</div>`);
      } else if (lr.status === "deferred") {
        const targetTime = pendingPostReset?.target_hhmm || (lr.deferred_until ? new Date(lr.deferred_until * 1000).toTimeString().slice(0, 5) : "—");
        metaLines.push(`<div>${escapeHtml(t("agyWarmupLastRunDeferred", { slot: lr.slot, age, time: targetTime }))}</div>`);
      } else if (lr.status === "skipped") {
        metaLines.push(`<div>${escapeHtml(t("agyWarmupLastRunSkipped", { slot: lr.slot, age }))}</div>`);
      } else if (lr.status === "desktop_offline") {
        metaLines.push(`<div>${escapeHtml(t("agyWarmupLastRunOffline", { slot: lr.slot, age }))}</div>`);
      } else {
        metaLines.push(`<div>${escapeHtml(t("agyWarmupLastRunErr", { slot: lr.slot, age, err: lr.error || lr.status }))}</div>`);
      }
    }

    const slotsHtml = slots
      .map(
        (slot, idx) => `<span class="warmup-slot-pill">
          <input type="time" class="warmup-time-input mono" data-agy-warmup-time data-slot-idx="${idx}" value="${escapeHtml(slot)}" ${busy ? "disabled" : ""} />
          <button type="button" class="warmup-slot-del" data-agy-action="warmup-del-slot" data-slot-idx="${idx}" title="${escapeHtml(t("codexWarmupRemoveSlot"))}" ${busy || slots.length <= 1 ? "disabled" : ""}>×</button>
        </span>`,
      )
      .join("");

    const bodyHtml = this.showWarmupDetails
      ? `<div class="agy-adv-panel">
          ${renderExternalSchedulesBanner(ext, "agy")}
          <div class="agy-toggle-desc">${escapeHtml(t("agyWarmupDesc"))}</div>
          <div class="agy-auto-chips" style="padding-top:1px;">
            <span class="agy-pill is-ok">${escapeHtml(t("agyWarmupScopeBadge"))}</span>
          </div>
          <div class="warmup-section">
            <div class="warmup-label">${escapeHtml(t("codexWarmupTimesLabel"))}</div>
            <div class="warmup-slots">
              ${slotsHtml}
              ${slots.length < 6 ? `<button type="button" class="btn btn-subtle" style="height:24px;padding:0 8px;font-size:11px;" data-agy-action="warmup-add-slot" ${busy ? "disabled" : ""}>${escapeHtml(t("codexWarmupAddSlot"))}</button>` : ""}
            </div>
            <div class="warmup-actions">
              <div class="warmup-actions-right">
                <button type="button" class="btn btn-primary" style="height:26px;padding:0 10px;font-size:11.5px;" data-agy-action="warmup-save" ${busy ? "disabled" : ""}>${escapeHtml(t("codexWarmupSave"))}</button>
                <button type="button" class="btn btn-subtle" style="height:26px;padding:0 10px;font-size:11.5px;" data-agy-action="warmup-run-now" ${busy ? "disabled" : ""}>${escapeHtml(this.warmupRunning || warmup.running ? t("codexWarmupRunning") : t("codexWarmupRunNow"))}</button>
              </div>
            </div>
          </div>
          ${metaLines.length ? `<div class="agy-auto-meta">${metaLines.join("")}</div>` : ""}
        </div>`
      : "";

    const pendingPillHtml =
      pendingPostReset && pendingPostReset.target_hhmm
        ? `<span class="agy-pill is-info mono tabular" title="${escapeHtml(t("codexWarmupBadgeDeferredTip", { slot: pendingPostReset.source_slot || "reset", time: pendingPostReset.target_hhmm }))}">${escapeHtml(t("codexWarmupBadgeDeferred", { time: pendingPostReset.target_hhmm }))}</span>`
        : "";
    const headerPillHtml = saved.enabled
      ? `<span class="agy-pill is-violet">${escapeHtml(t("codexWarmupOn"))}</span>
         <span class="agy-pill is-violet mono tabular" title="${escapeHtml(saved.times.join(", "))}">${escapeHtml(summarySlots)}</span>
         ${pendingPillHtml}`
      : extRedundant
        ? `<span class="agy-pill is-ok">${escapeHtml(t("warmupExtDetectedPill"))}</span>`
        : `<span class="agy-pill is-warn">${escapeHtml(t("codexWarmupOff"))}</span>`;

    return `<section class="agy-auto-card">
      <div class="agy-auto-head">
        <div class="agy-auto-head-left">
          <span class="agy-auto-title">${ICONS.bell}<span>${escapeHtml(t("agyWarmupTitleShort"))}</span></span>
          ${headerPillHtml}
        </div>
        <div class="agy-auto-head-right">
          <button type="button" class="agy-adv-btn ${this.showWarmupDetails ? "is-open" : ""}" data-agy-action="toggle-warmup-details" aria-expanded="${this.showWarmupDetails}">
            <span>${escapeHtml(this.showWarmupDetails ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
            <span aria-hidden="true">${this.showWarmupDetails ? "▴" : "▾"}</span>
          </button>
          <button type="button" class="agy-switch" role="switch" aria-checked="${draft.enabled}" aria-label="${escapeHtml(t("agyWarmupTitle"))}" data-agy-action="toggle-warmup" ${busy ? "disabled" : ""}>
            <span class="agy-switch-thumb"></span>
          </button>
        </div>
      </div>
      ${bodyHtml}
    </section>`;
  }

  private buildAccountCardHtml(
    acc: AgyAccountItem,
    ov: AgyOverviewPayload,
    switchOrder: number | null,
    isUnavailableForSwitch: boolean,
  ): string {
    const gemini = getGeminiPool(acc);
    const secondary = getSecondaryPool(acc, gemini);
    const exhausted = isGeminiWeeklyExhausted(acc);
    const displayName = formatAccountDisplayName(acc.name, acc.email, acc.accountId);
    const initial = Array.from(displayName)[0]?.toUpperCase() || "?";
    const isBusy = this.busyAccountId === acc.accountId || this.switchingAccountId === acc.accountId;
    const isSwitching = this.switchingAccountId === acc.accountId;
    const restartBlocked = ov.switchState?.status === "restart_pending" || ov.switchState?.rollback === "unconfirmed";

    const nowMs = Date.now();
    const renderWin = (label: string, win: AgyQuotaWindow | null | undefined, allowAssumedReset: boolean): string => {
      const assumedReset = allowAssumedReset && !acc.isActive && isWindowResetPassed(win, nowMs);
      const raw = assumedReset ? null : rawPct(win?.remainingPct);
      const tone = assumedReset ? "is-ok" : pctToneClass(raw);
      const width = assumedReset ? 0 : (raw === null ? 0 : raw);
      const pctLabel = assumedReset ? t("agyResetAssumed") : raw === null ? "—" : `${formatAgyPct(raw)}%`;
      const projectedNext =
        typeof win?.projectedNextResetAtMs === "number" && Number.isFinite(win.projectedNextResetAtMs) && win.projectedNextResetAtMs > nowMs
          ? win.projectedNextResetAtMs
          : null;
      const resetFooter = assumedReset
        ? projectedNext !== null
          ? `<div class="agy-win-reset">${escapeHtml(t("agyResetProjectedNext", { time: formatCompactMonthDayTime(projectedNext / 1000) }))}</div>`
          : ""
        : `<div class="agy-win-reset">${escapeHtml(formatWindowReset(win || null))}</div>`;
      return `<div class="agy-win ${assumedReset ? "is-assumed-reset" : ""}">
        <div class="agy-win-top">
          <span class="agy-win-name">${escapeHtml(label)}</span>
          <span class="agy-win-pct ${tone} tabular">${escapeHtml(pctLabel)}</span>
        </div>
        ${assumedReset ? "" : `<div class="agy-bar"><div class="agy-bar-fill ${tone}" style="width:${width}%"></div></div>`}
        ${resetFooter}
      </div>`;
    };

    const sec5hAssumed = !acc.isActive && isWindowResetPassed(secondary?.fiveHour, nowMs);
    const sec5hRaw = rawPct(secondary?.fiveHour?.remainingPct);
    const secWRaw = rawPct(secondary?.weekly?.remainingPct);
    const secondaryHtml = secondary
      ? `<div class="agy-secondary-strip">
          <span class="agy-pool-label">${escapeHtml(t("agyPoolSecondary"))}</span>
          <span class="agy-secondary-vals tabular">
            <span class="${sec5hAssumed ? "agy-sec-reset" : ""}">5H ${escapeHtml(sec5hAssumed ? t("agyResetAssumed") : sec5hRaw === null ? "—" : `${formatAgyPct(sec5hRaw)}%`)}</span>
            <span>·</span>
            <span>7D ${escapeHtml(secWRaw === null ? "—" : `${formatAgyPct(secWRaw)}%`)}</span>
          </span>
        </div>`
      : "";

    let actionBtn = "";
    if (acc.isActive) {
      actionBtn = "";
    } else if (!acc.switchable) {
      const blockText =
        acc.switchBlockReason === "missing_refresh_token"
          ? t("agyBlockMissingToken")
          : acc.switchBlockReason === "suspended"
            ? t("agyBlockSuspended")
            : acc.switchBlockReason === "auth_invalid"
              ? t("agyBlockAuthInvalid")
              : t("agyToastSwitchBlocked");
      actionBtn = `<span class="agy-pill is-err">${escapeHtml(blockText)}</span>`;
    } else {
      const btnCls = exhausted ? "btn btn-subtle" : "btn btn-primary";
      const btnText = isSwitching ? t("agySwitchingBtn") : exhausted ? t("agySwitchWeakBtn") : t("agySwitchBtn");
      actionBtn = `<button type="button" class="${btnCls}" data-agy-action="switch" data-agy-account-id="${escapeHtml(acc.accountId)}" ${isBusy || restartBlocked || Boolean(this.switchingAccountId) ? "disabled" : ""}>${escapeHtml(btnText)}</button>`;
    }

    const isNextCand =
      !acc.isActive &&
      Boolean(
        ov.autoSwitch?.nextCandidate &&
          (ov.autoSwitch.nextCandidate.accountId === acc.accountId ||
            ov.autoSwitch.nextCandidate.email.toLowerCase() === acc.email.toLowerCase()),
      );
    const confidence = getAccountQuotaConfidence(acc, nowMs);
    const refreshTip = directRefreshPolicyTip(acc, ov.directBackupQueryEnabled);
    const weeklyExhaustedPaused =
      !acc.isActive &&
      (acc.directRefreshPolicy?.reason === "weekly_exhausted_waiting_reset" ||
        acc.directRefreshPolicy?.reason === "weekly_exhausted_unknown_reset" ||
        exhausted);
    const updatedText = weeklyExhaustedPaused
      ? `${formatUpdatedAge(acc.quotaUpdatedAtMs)} · ${t("agyDirectPausedExhausted")}`
      : formatUpdatedAge(acc.quotaUpdatedAtMs);
    const updatedHintId = `agy-upd-${acc.accountId.replace(/[^a-zA-Z0-9_-]/g, "_")}`;

    const autoIncluded = acc.autoSwitchEnabled !== false;
    const isManualOnly = !acc.isActive && (acc.switchGroup === "manual_only" || !autoIncluded);
    const isLowWeeklyWarning = !acc.isActive && !exhausted && !isManualOnly && acc.switchGroup === "low_weekly_warning";
    const isTail = !acc.isActive && !exhausted && !isManualOnly && (acc.switchGroup === "tail_fallback" || isGeminiTailAccount(acc));
    let orderPillHtml = "";
    if (!acc.isActive && !isManualOnly) {
      if (isUnavailableForSwitch || switchOrder === null) {
        const pendingCalibration = acc.switchable && acc.switchGroup === "unavailable";
        const label = pendingCalibration ? t("agySwitchOrderPendingCal") : t("agySwitchOrderUnavailable");
        const tip = pendingCalibration ? t("agySwitchOrderPendingCalTip") : t("agySwitchOrderUnavailableTip");
        orderPillHtml = `<span class="agy-pill ${pendingCalibration ? "is-info" : "is-err"} is-rank" title="${escapeHtml(tip)}">${escapeHtml(label)}</span>`;
      } else if (isNextCand) {
        orderPillHtml = `<span class="agy-pill is-accent is-rank mono tabular" title="${escapeHtml(t("agySwitchOrderNextTip", { n: switchOrder }))}">${escapeHtml(t("agySwitchOrderNext", { n: switchOrder }))}</span>`;
      } else if (isTail) {
        orderPillHtml = `<span class="agy-pill is-warn is-rank mono tabular" title="${escapeHtml(t("agySwitchOrderFallbackTip", { n: switchOrder }))}">${escapeHtml(t("agySwitchOrderFallback", { n: switchOrder }))}</span>`;
      } else if (isLowWeeklyWarning) {
        orderPillHtml = `<span class="agy-pill is-warn is-rank mono tabular" title="${escapeHtml(t("agySwitchOrderLowWeeklyTip", { n: switchOrder }))}">${escapeHtml(t("agySwitchOrderRank", { n: switchOrder }))}</span>`;
      } else {
        const toneCls = resolveRankPillTone(acc.switchGroup, {
          isExhausted: exhausted,
          isPaused: acc.switchGroup === "five_hour_limited",
          isAssumedReset: acc.switchGroup === "assumed_reset",
        });
        orderPillHtml = `<span class="agy-pill ${toneCls} is-rank mono tabular" title="${escapeHtml(t("agySwitchOrderRankTip", { n: switchOrder }))}">${escapeHtml(t("agySwitchOrderRank", { n: switchOrder }))}</span>`;
      }
    }

    return `<article class="agy-card ${acc.isActive ? "is-active" : ""}" data-agy-account="${escapeHtml(acc.accountId)}">
      <div class="agy-card-head">
        <div class="agy-avatar" aria-hidden="true">${escapeHtml(initial)}</div>
        <div class="agy-card-ident">
          <div class="agy-card-name-row">
            <span class="agy-card-name">${escapeHtml(displayName)}</span>
            ${acc.isActive ? `<span class="agy-pill is-ok">${escapeHtml(t("agyActiveBadge"))}</span>` : orderPillHtml}
            ${acc.tierLabel ? `<span class="agy-pill is-accent">${escapeHtml(acc.tierLabel)}</span>` : ""}
            <button type="button" class="agy-queue-tag ${autoIncluded ? "is-on" : "is-manual"}" data-agy-action="toggle-auto-switch" data-agy-account-id="${escapeHtml(acc.accountId)}" title="${escapeHtml(autoIncluded ? t("autoQueueTipOn") : t("autoQueueTipOff"))}" ${this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(autoIncluded ? t("autoQueueBtnOn") : t("autoQueueBtnOff"))}</button>
            ${
              acc.remoteSupported === false
                ? `<span class="agy-pill is-err" title="${escapeHtml(t("agyEnterpriseNoMobileTip"))}">${escapeHtml(t("agyEnterpriseNoMobileBadge"))}</span>`
                : `<button type="button" class="agy-mobile-tag ${acc.mobileReady ? "is-on" : ""}" data-agy-action="toggle-mobile-ready" data-agy-account-id="${escapeHtml(acc.accountId)}" title="${escapeHtml(acc.mobileReady ? t("agyMobileReadyTipOn") : t("agyMobileReadyTipOff"))}" ${this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(acc.mobileReady ? t("agyMobileReadyBtnOn") : t("agyMobileReadyBtnOff"))}</button>`
            }
            ${confidence ? `<span class="agy-pill ${confidence.cls}" title="${escapeHtml(confidence.tip)}">${escapeHtml(confidence.label)}</span>` : ""}
            ${!acc.isActive && exhausted ? `<span class="agy-pill is-err">${escapeHtml(t("agyWeeklyExhaustedBadge"))}</span>` : isTail ? `<span class="agy-pill is-warn">${escapeHtml(t("agyTailFallbackBadge"))}</span>` : isLowWeeklyWarning ? `<span class="agy-pill is-warn">${escapeHtml(t("agyLowWeeklyWarningBadge"))}</span>` : ""}
          </div>
          <div class="agy-card-email" title="${escapeHtml(acc.email)}">${escapeHtml(acc.email)}</div>
        </div>
      </div>
      <div class="agy-quota-box">
        <div class="agy-pool-label">${escapeHtml(t("agyPoolGemini"))}</div>
        <div class="agy-win-pair">
          ${renderWin(t("agyWin5h"), gemini?.fiveHour, true)}
          ${renderWin(t("agyWinWeekly"), gemini?.weekly, true)}
        </div>
      </div>
      ${secondaryHtml}
      <div class="agy-card-foot">
        <span class="agy-updated" id="${escapeHtml(updatedHintId)}">${escapeHtml(updatedText)}</span>
        <div class="agy-card-actions">
          ${!acc.isActive ? `<button type="button" class="btn btn-subtle" data-agy-action="remove-account" data-agy-account-id="${escapeHtml(acc.accountId)}" ${isBusy || this.refreshingAll ? "disabled" : ""}>${escapeHtml(t("agyRemoveBtn"))}</button>` : ""}
          <button type="button" class="btn btn-subtle" data-agy-action="refresh-one" data-agy-account-id="${escapeHtml(acc.accountId)}" ${isBusy || this.refreshingAll ? "disabled" : ""} ${refreshTip ? `title="${escapeHtml(refreshTip)}" aria-describedby="${escapeHtml(updatedHintId)}"` : ""}>${escapeHtml(t("agyRefreshOne"))}</button>
          ${actionBtn}
        </div>
      </div>
    </article>`;
  }
}
