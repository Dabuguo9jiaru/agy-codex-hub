import type { App } from "@modelcontextprotocol/ext-apps";
import { getLang, t } from "./i18n.js";
import { ICONS } from "./icons.js";
import {
  confirmDialog,
  copyWithFeedback,
  escapeHtml,
  extractStructuredPayload,
  formatClockTime,
  openExternalLink,
  showToast,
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
}

export interface AgyQuotaPool {
  poolKey: string;
  label: string;
  fiveHour: AgyQuotaWindow | null;
  weekly: AgyQuotaWindow | null;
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
  pools: AgyQuotaPool[];
}

export interface AgySwitchState {
  status: "idle" | "restart_pending" | "verified" | "failed";
  targetEmail: string | null;
  rollback: "not_needed" | "reported_restored" | "unconfirmed";
  messageCode: string | null;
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

export interface AgyAutoSwitchLastEvent {
  trigger: "quota_blocked" | "proactive_earliest_reset";
  atMs: number;
  targetEmail: string | null;
  outcome: "restart_scheduled" | "verified" | "blocked" | "failed";
  reasonCode: string | null;
}

export interface AgyAutoSwitchState {
  enabled: boolean;
  proactiveEarliestReset: boolean;
  status: AgyAutoSwitchStatus;
  reasonCode: string | null;
  cooldownUntilMs: number | null;
  nextCandidate: AgyAutoSwitchCandidate | null;
  lastEvent: AgyAutoSwitchLastEvent | null;
}

export interface AgyOffloadAdvice {
  status: "healthy" | "low_no_standby" | "exhausted_no_standby" | "standby_available" | "unknown";
  geminiFiveHourPct: number | null;
  geminiWeeklyPct: number | null;
  hasEligibleStandby: boolean;
  secondaryPoolUsable: boolean;
  recommendedStrategy: "codex_first" | null;
}

export interface AgyOverviewPayload {
  schemaVersion: 1;
  available: boolean;
  unavailableReason: string | null;
  viewerAvailable: boolean;
  viewerError: string | null;
  directBackupQueryEnabled: boolean;
  codexBusy?: boolean;
  active: {
    email: string | null;
    source: AgyActiveSource;
  };
  accounts: AgyAccountItem[];
  switchState: AgySwitchState;
  autoSwitch?: AgyAutoSwitchState;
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
}

export interface AgySetAutoSwitchPayload {
  schemaVersion: 1;
  autoSwitch: AgyAutoSwitchState;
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
  display: grid; gap: 8px; padding: 10px 12px;
  border: 1px solid var(--fg-border); border-radius: var(--fg-radius-sm);
  background: var(--fg-surface-2);
}
.agy-auto-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.agy-auto-title { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text); display: inline-flex; align-items: center; gap: 6px; }
.agy-toggle-row {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 6px 0; border-top: 1px solid var(--fg-border);
}
.agy-toggle-row.is-disabled { opacity: 0.62; }
.agy-toggle-row:first-of-type { border-top: 0; padding-top: 2px; }
.agy-toggle-text { display: grid; gap: 2px; min-width: 0; }
.agy-toggle-label { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); color: var(--fg-text); }
.agy-toggle-desc { font-size: var(--fg-fs-xs); color: var(--fg-muted); line-height: 1.4; }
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
.agy-pill.is-warn { color: var(--fg-warn); border-color: color-mix(in srgb, var(--fg-warn) 45%, var(--fg-border)); background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface)); }
.agy-pill.is-err { color: var(--fg-err); border-color: color-mix(in srgb, var(--fg-err) 45%, var(--fg-border)); background: color-mix(in srgb, var(--fg-err) 11%, var(--fg-surface)); }
.agy-pill.is-accent { color: var(--fg-accent); border-color: color-mix(in srgb, var(--fg-accent) 42%, var(--fg-border)); background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface)); }
.agy-quota-box {
  display: grid; gap: 6px; padding: 8px 9px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
}
.agy-pool-label { font-size: 10px; font-weight: var(--fg-w-semibold); letter-spacing: 0.04em; color: var(--fg-subtle); }
.agy-win-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.agy-win { display: grid; gap: 3px; min-width: 0; }
.agy-win-top { display: flex; justify-content: space-between; align-items: baseline; gap: 4px; font-size: var(--fg-fs-xs); }
.agy-win-name { color: var(--fg-muted); }
.agy-win-pct { font-family: var(--fg-mono); font-weight: var(--fg-w-semibold); }
.agy-win-pct.is-ok { color: var(--fg-ok); }
.agy-win-pct.is-warn { color: var(--fg-warn); }
.agy-win-pct.is-err { color: var(--fg-err); }
.agy-bar { height: 5px; border-radius: 999px; background: color-mix(in srgb, var(--fg-muted) 20%, transparent); overflow: hidden; }
.agy-bar-fill { height: 100%; border-radius: 999px; background: var(--fg-ok); transition: width 200ms ease; }
.agy-bar-fill.is-warn { background: var(--fg-warn); }
.agy-bar-fill.is-err { background: var(--fg-err); }
.agy-win-reset { font-size: 11px; color: var(--fg-subtle); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.agy-secondary-strip {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px;
  padding: 5px 9px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  font-size: 11px; color: var(--fg-muted);
}
.agy-secondary-vals { display: inline-flex; align-items: center; gap: 8px; font-family: var(--fg-mono); }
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

function clampPct(val: number | null | undefined): number | null {
  if (typeof val !== "number" || !Number.isFinite(val)) return null;
  return Math.max(0, Math.min(100, Math.round(val)));
}

function pctToneClass(pct: number | null): string {
  if (pct === null) return "";
  if (pct <= 0) return "is-err";
  if (pct <= 25) return "is-warn";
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

function formatWindowReset(win: AgyQuotaWindow | null): string {
  if (!win) return t("agyResetUnknown");
  if (win.isResetPassed) return t("agyResetPassed");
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
  const pct = clampPct(w.remainingPct);
  return pct !== null && pct <= 0 && !w.isResetPassed;
}

function isGeminiEligible(acc: AgyAccountItem): boolean {
  if (!acc.switchable) return false;
  const g = getGeminiPool(acc);
  const w = g?.weekly;
  if (!w) return false;
  const wp = clampPct(w.remainingPct);
  if (wp === null || wp <= 0) return false;
  const fh = g?.fiveHour;
  if (fh) {
    const fp = clampPct(fh.remainingPct);
    if (fp !== null && fp <= 0 && !(typeof fh.resetAtMs === "number" && fh.resetAtMs <= Date.now())) {
      return false;
    }
  }
  return true;
}

function sortAccounts(accounts: AgyAccountItem[]): AgyAccountItem[] {
  const now = Date.now();
  const rankBucket = (acc: AgyAccountItem): number => {
    if (acc.isActive) return 0;
    if (isGeminiEligible(acc)) return 1;
    if (acc.switchable) return 2;
    return 3;
  };
  const futureReset = (win: AgyQuotaWindow | null | undefined): number => {
    if (!win || typeof win.resetAtMs !== "number" || !Number.isFinite(win.resetAtMs) || win.resetAtMs <= now) {
      return Number.POSITIVE_INFINITY;
    }
    return win.resetAtMs;
  };
  return [...accounts].sort((a, b) => {
    const ba = rankBucket(a);
    const bb = rankBucket(b);
    if (ba !== bb) return ba - bb;
    const ga = getGeminiPool(a);
    const gb = getGeminiPool(b);
    const wa = futureReset(ga?.weekly);
    const wb = futureReset(gb?.weekly);
    if (wa !== wb) return wa - wb;
    const fa = futureReset(ga?.fiveHour);
    const fb = futureReset(gb?.fiveHour);
    if (fa !== fb) return fa - fb;
    const wpa = ga?.weekly?.remainingPct ?? -1;
    const wpb = gb?.weekly?.remainingPct ?? -1;
    if (wpa !== wpb) return wpb - wpa;
    return a.accountId.localeCompare(b.accountId);
  });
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

function autoStatusMeta(auto: AgyAutoSwitchState): { label: string; cls: string } {
  if (auto.reasonCode === "viewer_auto_switch_enabled") {
    return { label: t("agyAutoStatusYielded"), cls: "is-warn" };
  }
  if (auto.reasonCode === "deferred_codex_busy") {
    return { label: t("agyAutoStatusCodexBusy"), cls: "is-warn" };
  }
  switch (auto.status) {
    case "watching": return { label: t("agyAutoStatusWatching"), cls: "is-ok" };
    case "blocked_no_candidates": return { label: t("agyAutoStatusNoCandidates"), cls: "" };
    case "cooldown": return { label: t("agyAutoStatusCooldown"), cls: "is-warn" };
    case "switching": return { label: t("agyAutoStatusSwitching"), cls: "is-accent" };
    case "waiting_idle": return { label: t("agyAutoStatusWaitingIdle"), cls: "is-accent" };
    case "error": return { label: t("agyAutoStatusError"), cls: "is-err" };
    default: return { label: t("agyAutoStatusDisabled"), cls: "" };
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
  onOffloadCodexFirst?: () => Promise<void> | void;
}

export class AgyAccountsController {
  private readonly app: App;
  private readonly surface: "sidebar" | "dashboard";
  private readonly isVisible: () => boolean;
  private readonly onStateChange?: () => void;
  private readonly isCodexEnabled?: () => boolean;
  private readonly onOffloadCodexFirst?: () => Promise<void> | void;

  public overview: AgyOverviewPayload | null = null;
  public loading = false;
  public loadError = false;

  private hostEl: HTMLElement | null = null;
  private lastHtml = "";
  private pollTimer: number | null = null;
  private inFlightOverview = false;
  private refreshingAll = false;
  private busyAccountId: string | null = null;
  private switchingAccountId: string | null = null;
  private autoSwitchSaving = false;
  private offloading = false;
  private lastSwitchHandoff: { targetEmail: string | null; handoffUrl: string | null } | null = null;
  private pollErrorCount = 0;
  private disposed = false;

  constructor(options: AgyControllerOptions) {
    this.app = options.app;
    this.surface = options.surface;
    this.isVisible = options.isVisible;
    this.onStateChange = options.onStateChange;
    this.isCodexEnabled = options.isCodexEnabled;
    this.onOffloadCodexFirst = options.onOffloadCodexFirst;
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
    this.hostEl = null;
    this.lastHtml = "";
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
    const delayMs = Math.min(120000, baseMs * Math.pow(2, Math.min(3, this.pollErrorCount)));
    this.pollTimer = window.setTimeout(() => {
      this.pollTimer = null;
      if (this.disposed) return;
      if (!document.hidden) {
        void this.fetchOverview(true).finally(() => this.syncPolling());
      }
    }, delayMs);
  }

  public async fetchOverview(silent = false): Promise<void> {
    if (this.disposed || this.inFlightOverview) return;
    this.inFlightOverview = true;
    if (!silent && !this.overview) {
      this.loading = true;
      this.render();
    }
    try {
      const res = await this.app.callServerTool({
        name: "codex_app_agy_overview",
        arguments: { includeAutoSwitch: true },
      });
      if (this.disposed) return;
      if (res?.isError) {
        this.loadError = true;
        this.pollErrorCount += 1;
      } else {
        const data = extractStructuredPayload<AgyOverviewPayload>(res);
        if (data && data.schemaVersion === 1) {
          this.overview = data;
          this.loadError = false;
          this.pollErrorCount = 0;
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
      if (!this.disposed) {
        this.loadError = true;
        this.pollErrorCount += 1;
      }
    } finally {
      this.inFlightOverview = false;
      this.loading = false;
      if (!this.disposed) {
        this.onStateChange?.();
        this.render();
        this.syncPolling();
      }
    }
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
    if (action === "offload-codex-first") {
      if (!this.onOffloadCodexFirst || this.offloading) return true;
      if (this.isCodexEnabled && !this.isCodexEnabled()) return true;
      this.offloading = true;
      this.render();
      try {
        await this.onOffloadCodexFirst();
      } finally {
        this.offloading = false;
        if (!this.disposed) this.render();
      }
      return true;
    }
    return false;
  }

  private async refreshAllAccounts(): Promise<void> {
    if (this.refreshingAll) return;
    this.refreshingAll = true;
    this.render();
    try {
      await this.fetchOverview(true);
      const ov = this.overview;
      if (ov && ov.available && ov.viewerAvailable) {
        const targets = ov.accounts.filter((a) => a.isActive || ov.directBackupQueryEnabled);
        for (const acc of targets) {
          if (this.disposed) break;
          try {
            await this.app.callServerTool({
              name: "codex_app_agy_refresh_quota",
              arguments: { accountId: acc.accountId },
            });
          } catch {
            // Continue refreshing remaining accounts safely.
          }
        }
        await this.fetchOverview(true);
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
        name: "codex_app_agy_refresh_quota",
        arguments: { accountId },
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgyRefreshPayload>(res) : null;
      if (!data) {
        showToast(t("agyToastRefreshFailed"), true);
      } else if (data.status === "updated") {
        showToast(t("agyToastRefreshed"));
      } else if (data.status === "unchanged") {
        showToast(t("agyToastRefreshUnchanged"));
      } else if (data.status === "backoff") {
        showToast(t("agyToastRefreshBackoff"), true);
      } else if (data.status === "blocked" || data.status === "skipped") {
        showToast(t("agyToastRefreshBlocked"), true);
      } else {
        showToast(t("agyToastRefreshFailed"), true);
      }
      await this.fetchOverview(true);
    } catch {
      if (!this.disposed) showToast(t("agyToastRefreshFailed"), true);
    } finally {
      this.busyAccountId = null;
      if (!this.disposed) this.render();
    }
  }

  private async updateAutoSwitch(patch: { enabled?: boolean; proactiveEarliestReset?: boolean }): Promise<void> {
    if (this.autoSwitchSaving) return;
    this.autoSwitchSaving = true;
    this.render();
    try {
      const res = await this.app.callServerTool({
        name: "codex_app_agy_set_auto_switch",
        arguments: patch,
      });
      if (this.disposed) return;
      const data = !res?.isError ? extractStructuredPayload<AgySetAutoSwitchPayload>(res) : null;
      if (data?.autoSwitch && this.overview) {
        const persistedOk =
          data.autoSwitch.status !== "error" &&
          data.autoSwitch.reasonCode !== "auto_switch_persistence_failed" &&
          (patch.enabled === undefined || data.autoSwitch.enabled === patch.enabled) &&
          (patch.proactiveEarliestReset === undefined ||
            data.autoSwitch.proactiveEarliestReset === patch.proactiveEarliestReset);
        if (persistedOk) {
          this.overview = { ...this.overview, autoSwitch: data.autoSwitch };
        }
        showToast(persistedOk ? t("agyToastAutoSaved") : t("agyToastAutoFailed"), !persistedOk);
      } else {
        showToast(t("agyToastAutoFailed"), true);
      }
    } catch {
      if (!this.disposed) showToast(t("agyToastAutoFailed"), true);
    } finally {
      this.autoSwitchSaving = false;
      if (!this.disposed) {
        this.onStateChange?.();
        this.render();
      }
    }
  }

  private async switchAccount(accountId: string, confirmationId?: string, codexBusyConfirmed = false): Promise<void> {
    if (this.switchingAccountId) return;
    const targetAcc = this.overview?.accounts.find((a) => a.accountId === accountId);
    const targetEmail = targetAcc?.email || accountId;

    let busyAcked = codexBusyConfirmed;
    if (!busyAcked) {
      await this.fetchOverview(true);
      if (this.disposed) return;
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
    }

    this.switchingAccountId = accountId;
    this.render();
    let followUpConfirmId: string | null = null;
    try {
      const args: Record<string, string> = { accountId };
      if (confirmationId) args.confirmationId = confirmationId;
      const res = await this.app.callServerTool({
        name: "codex_app_agy_switch_account",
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
        };
        showToast(t("agyToastSwitchScheduled"));
      } else if (data.status === "already_active") {
        showToast(t("agyToastSwitchAlready"));
      } else if (data.status === "blocked") {
        showToast(t("agyToastSwitchBlocked"), true);
      } else {
        showToast(t("agyToastSwitchFailed"), true);
      }
    } catch {
      if (!this.disposed) showToast(t("agyToastSwitchFailed"), true);
    } finally {
      this.switchingAccountId = null;
      if (!this.disposed) {
        await this.fetchOverview(true);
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
      if (win.isResetPassed) return true;
      if (typeof win.resetAtMs === "number" && Number.isFinite(win.resetAtMs) && win.resetAtMs <= nowMs) {
        return updatedMs === null || updatedMs < win.resetAtMs;
      }
      return false;
    };
    const h5 = clampPct(adv.geminiFiveHourPct);
    const w7 = clampPct(adv.geminiWeeklyPct);
    const h5LowFresh = h5 !== null && h5 <= 15 && !isWindowStale(g?.fiveHour);
    const w7LowFresh = w7 !== null && w7 <= 15 && !isWindowStale(g?.weekly);
    if (!h5LowFresh && !w7LowFresh) return null;
    const isExhausted = (h5LowFresh && h5 === 0) || (w7LowFresh && w7 === 0);
    return {
      status: isExhausted ? "exhausted_no_standby" : "low_no_standby",
      severity: isExhausted ? "err" : "warn",
      h5,
      w7,
      secondaryPoolUsable: Boolean(adv.secondaryPoolUsable),
      canOffload: Boolean(this.onOffloadCodexFirst && (!this.isCodexEnabled || this.isCodexEnabled())),
      offloading: this.offloading,
    };
  }

  public async triggerOffload(): Promise<void> {
    if (!this.onOffloadCodexFirst || this.offloading) return;
    if (this.isCodexEnabled && !this.isCodexEnabled()) return;
    this.offloading = true;
    this.onStateChange?.();
    this.render(true);
    try {
      await this.onOffloadCodexFirst();
    } finally {
      this.offloading = false;
      if (!this.disposed) {
        this.onStateChange?.();
        this.render(true);
      }
    }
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
    this.lastHtml = html;
    el.innerHTML = html;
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

    const activeEmail = ov.active?.email;
    const srcCls = ov.active?.source === "host_live" ? "is-ok" : "";
    const bannerHtml = this.buildSwitchBannerHtml(ov);
    const offloadHtml = this.buildOffloadAdviceHtml(ov);
    const autoHtml = ov.autoSwitch ? this.buildAutoSwitchHtml(ov.autoSwitch) : "";
    const sorted = sortAccounts(ov.accounts);
    const cardsHtml = sorted.length
      ? `<div class="agy-grid">${sorted.map((acc) => this.buildAccountCardHtml(acc, ov)).join("")}</div>`
      : `<div class="agy-unavail-box"><span class="muted">${escapeHtml(t("agyEmptyAccounts"))}</span></div>`;

    return `<div class="agy-root ${isWide ? "is-wide" : ""}">
      <div class="agy-head">
        <div class="agy-head-left">
          <div class="agy-head-title-row">
            <span class="agy-head-title">${escapeHtml(t("agyTitle"))}</span>
            <span class="agy-pill ${srcCls}">${escapeHtml(sourceLabel(ov.active?.source || "none"))}</span>
            ${ov.codexBusy ? `<span class="agy-pill is-warn">${escapeHtml(t("agyAutoStatusCodexBusy"))}</span>` : ""}
          </div>
          <div class="agy-head-sub">${escapeHtml(activeEmail ? t("agySubtitle", { email: activeEmail }) : t("agySubtitleNone"))}</div>
        </div>
        <button type="button" class="btn btn-subtle" data-agy-action="refresh-all" ${this.refreshingAll ? "disabled" : ""}>
          ${ICONS.refresh}<span>${escapeHtml(this.refreshingAll ? t("agyRefreshing") : t("agyRefreshAll"))}</span>
        </button>
      </div>
      <div class="agy-iso-hint">${escapeHtml(t("agyCrossIsolationHint"))}</div>
      ${bannerHtml}
      ${offloadHtml}
      ${autoHtml}
      ${cardsHtml}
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
    const codexAvailable = !this.isCodexEnabled || this.isCodexEnabled();
    const btnHtml =
      this.onOffloadCodexFirst && codexAvailable
        ? `<div class="agy-banner-actions">
            <button type="button" class="btn btn-primary" data-agy-action="offload-codex-first" ${this.offloading ? "disabled" : ""}>${ICONS.bolt}<span>${escapeHtml(t("agyOffloadBtn"))}</span></button>
          </div>`
        : "";
    return `<div class="agy-banner ${isExhausted ? "is-err" : "is-warn"}" role="status">
      <div class="agy-banner-title">${escapeHtml(title)}</div>
      <div class="agy-banner-desc">${escapeHtml(desc)}</div>
      ${secondaryTip}
      ${btnHtml}
    </div>`;
  }

  private buildSwitchBannerHtml(ov: AgyOverviewPayload): string {
    const sw = ov.switchState;
    if (sw.status === "failed") {
      const desc =
        sw.rollback === "reported_restored"
          ? t("agyBannerRollbackRestored")
          : sw.rollback === "unconfirmed"
            ? t("agyBannerRollbackUnconfirmed")
            : t("agyBannerFailedGeneric");
      return `<div class="agy-banner is-err" role="status">
        <div class="agy-banner-title">${escapeHtml(t("agyBannerFailedTitle"))}</div>
        <div class="agy-banner-desc">${escapeHtml(desc)}</div>
      </div>`;
    }
    if (sw.status === "restart_pending" || this.lastSwitchHandoff) {
      const targetEmail = sw.targetEmail || this.lastSwitchHandoff?.targetEmail || "";
      const chooserUrl = this.lastSwitchHandoff?.handoffUrl || buildFallbackChooserUrl(targetEmail);
      return `<div class="agy-banner is-info" role="status">
        <div class="agy-banner-title">${escapeHtml(t("agyBannerRestartPendingTitle", { email: targetEmail }))}</div>
        <div class="agy-banner-desc">${escapeHtml(t("agyBannerRestartPendingDesc"))}</div>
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
      return `<div class="agy-banner is-ok" role="status">
        <div class="agy-banner-title">${escapeHtml(t("agyBannerVerifiedTitle", { email: sw.targetEmail }))}</div>
        <div class="agy-banner-desc">${escapeHtml(t("agyBannerVerifiedDesc"))}</div>
      </div>`;
    }
    return "";
  }

  private buildAutoSwitchHtml(auto: AgyAutoSwitchState): string {
    const status = autoStatusMeta(auto);
    const metaLines: string[] = [];
    if (auto.reasonCode === "viewer_auto_switch_enabled") {
      metaLines.push(`<div class="agy-banner is-warn">${escapeHtml(t("agyAutoYieldBanner"))}</div>`);
    } else if (auto.reasonCode === "deferred_codex_busy") {
      metaLines.push(`<div class="agy-banner is-warn">${escapeHtml(t("agyAutoCodexBusyBanner"))}</div>`);
    }
    if (auto.nextCandidate) {
      metaLines.push(
        `<div>${escapeHtml(t("agyAutoNextCandidate", { email: auto.nextCandidate.email, reason: selectionReasonText(auto.nextCandidate.selectionReason) }))}</div>`,
      );
    } else if (auto.enabled && auto.reasonCode !== "viewer_auto_switch_enabled") {
      metaLines.push(`<div>${escapeHtml(t("agyAutoNoCandidate"))}</div>`);
    }
    if (auto.status === "cooldown" && typeof auto.cooldownUntilMs === "number") {
      metaLines.push(`<div>${escapeHtml(t("agyAutoCooldownUntil", { time: formatClockTime(auto.cooldownUntilMs / 1000) }))}</div>`);
    }
    if (auto.lastEvent) {
      metaLines.push(
        `<div>${escapeHtml(t("agyAutoLastEvent", { target: auto.lastEvent.targetEmail || "—", outcome: eventOutcomeText(auto.lastEvent.outcome), age: formatUpdatedAge(auto.lastEvent.atMs) }))}</div>`,
      );
    }

    return `<section class="agy-auto-card">
      <div class="agy-auto-head">
        <span class="agy-auto-title">${ICONS.bolt}<span>${escapeHtml(t("agyAutoTitle"))}</span></span>
        <span class="agy-pill ${status.cls}">${escapeHtml(status.label)}</span>
      </div>
      <div class="agy-toggle-row">
        <div class="agy-toggle-text">
          <span class="agy-toggle-label">${escapeHtml(t("agyAutoEnableLabel"))}</span>
          <span class="agy-toggle-desc">${escapeHtml(t("agyAutoEnableDesc"))}</span>
        </div>
        <button type="button" class="agy-switch" role="switch" aria-checked="${auto.enabled}" aria-label="${escapeHtml(t("agyAutoEnableLabel"))}" data-agy-action="toggle-auto" ${this.autoSwitchSaving ? "disabled" : ""}>
          <span class="agy-switch-thumb"></span>
        </button>
      </div>
      <div class="agy-toggle-row ${auto.enabled ? "" : "is-disabled"}">
        <div class="agy-toggle-text">
          <span class="agy-toggle-label">${escapeHtml(t("agyAutoProactiveLabel"))}</span>
          <span class="agy-toggle-desc">${escapeHtml(t("agyAutoProactiveDesc"))}</span>
        </div>
        <button type="button" class="agy-switch" role="switch" aria-checked="${auto.proactiveEarliestReset}" aria-label="${escapeHtml(t("agyAutoProactiveLabel"))}" data-agy-action="toggle-proactive" ${!auto.enabled || this.autoSwitchSaving ? "disabled" : ""}>
          <span class="agy-switch-thumb"></span>
        </button>
      </div>
      ${metaLines.length ? `<div class="agy-auto-meta">${metaLines.join("")}</div>` : ""}
    </section>`;
  }

  private buildAccountCardHtml(acc: AgyAccountItem, ov: AgyOverviewPayload): string {
    const gemini = getGeminiPool(acc);
    const secondary = getSecondaryPool(acc, gemini);
    const exhausted = isGeminiWeeklyExhausted(acc);
    const displayName = (acc.name || acc.email.split("@")[0] || "?").trim();
    const initial = Array.from(displayName)[0]?.toUpperCase() || "?";
    const isBusy = this.busyAccountId === acc.accountId || this.switchingAccountId === acc.accountId;
    const isSwitching = this.switchingAccountId === acc.accountId;
    const restartBlocked = ov.switchState?.status === "restart_pending" || ov.switchState?.rollback === "unconfirmed";

    const renderWin = (label: string, win: AgyQuotaWindow | null | undefined): string => {
      const pct = clampPct(win?.remainingPct);
      const tone = pctToneClass(pct);
      const width = pct === null ? 0 : pct;
      return `<div class="agy-win">
        <div class="agy-win-top">
          <span class="agy-win-name">${escapeHtml(label)}</span>
          <span class="agy-win-pct ${tone} tabular">${pct === null ? "—" : `${pct}%`}</span>
        </div>
        <div class="agy-bar"><div class="agy-bar-fill ${tone}" style="width:${width}%"></div></div>
        <div class="agy-win-reset">${escapeHtml(formatWindowReset(win || null))}</div>
      </div>`;
    };

    const sec5h = clampPct(secondary?.fiveHour?.remainingPct);
    const secW = clampPct(secondary?.weekly?.remainingPct);
    const secondaryHtml = secondary
      ? `<div class="agy-secondary-strip">
          <span class="agy-pool-label">${escapeHtml(t("agyPoolSecondary"))}</span>
          <span class="agy-secondary-vals tabular">
            <span>5H ${sec5h === null ? "—" : `${sec5h}%`}</span>
            <span>·</span>
            <span>7D ${secW === null ? "—" : `${secW}%`}</span>
          </span>
        </div>`
      : "";

    let actionBtn = "";
    if (acc.isActive) {
      actionBtn = `<span class="agy-pill is-ok">${escapeHtml(t("agyActiveBadge"))}</span>`;
    } else if (!acc.switchable) {
      const blockText =
        acc.switchBlockReason === "missing_refresh_token"
          ? t("agyBlockMissingToken")
          : acc.switchBlockReason === "suspended"
            ? t("agyBlockSuspended")
            : acc.switchBlockReason === "auth_invalid"
              ? t("agyBlockAuthInvalid")
              : t("agyToastSwitchBlocked");
      actionBtn = `<span class="agy-pill">${escapeHtml(blockText)}</span>`;
    } else {
      const btnCls = exhausted ? "btn btn-subtle" : "btn btn-primary";
      const btnText = isSwitching ? t("agySwitchingBtn") : exhausted ? t("agySwitchWeakBtn") : t("agySwitchBtn");
      actionBtn = `<button type="button" class="${btnCls}" data-agy-action="switch" data-agy-account-id="${escapeHtml(acc.accountId)}" ${isBusy || restartBlocked || Boolean(this.switchingAccountId) ? "disabled" : ""}>${escapeHtml(btnText)}</button>`;
    }

    return `<article class="agy-card ${acc.isActive ? "is-active" : ""}" data-agy-account="${escapeHtml(acc.accountId)}">
      <div class="agy-card-head">
        <div class="agy-avatar" aria-hidden="true">${escapeHtml(initial)}</div>
        <div class="agy-card-ident">
          <div class="agy-card-name-row">
            <span class="agy-card-name">${escapeHtml(displayName)}</span>
            ${acc.tierLabel ? `<span class="agy-pill is-accent">${escapeHtml(acc.tierLabel)}</span>` : ""}
            ${acc.isActive ? `<span class="agy-pill is-ok">${escapeHtml(t("agyActiveBadge"))}</span>` : ""}
            ${!acc.isActive && exhausted ? `<span class="agy-pill is-err">${escapeHtml(t("agyWeeklyExhaustedBadge"))}</span>` : ""}
          </div>
          <div class="agy-card-email" title="${escapeHtml(acc.email)}">${escapeHtml(acc.email)}</div>
        </div>
      </div>
      <div class="agy-quota-box">
        <div class="agy-pool-label">${escapeHtml(t("agyPoolGemini"))}</div>
        <div class="agy-win-pair">
          ${renderWin(t("agyWin5h"), gemini?.fiveHour)}
          ${renderWin(t("agyWinWeekly"), gemini?.weekly)}
        </div>
      </div>
      ${secondaryHtml}
      <div class="agy-card-foot">
        <span class="agy-updated">${escapeHtml(formatUpdatedAge(acc.quotaUpdatedAtMs))}</span>
        <div class="agy-card-actions">
          <button type="button" class="btn btn-subtle" data-agy-action="refresh-one" data-agy-account-id="${escapeHtml(acc.accountId)}" ${isBusy || this.refreshingAll ? "disabled" : ""}>${escapeHtml(t("agyRefreshOne"))}</button>
          ${actionBtn}
        </div>
      </div>
    </article>`;
  }
}
