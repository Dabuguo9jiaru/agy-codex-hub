import { App } from "@modelcontextprotocol/ext-apps";
import { onLangChange, t, toggleLang } from "./i18n.js";
import { ICONS, stepKindIcon } from "./icons.js";
import { ParticleOrb, resolveOrbPhase, type OrbState } from "./particle-orb.js";
import {
  applyThemeFromContext,
  copyWithFeedback,
  escapeHtml,
  extractStructuredPayload,
  flashCopyButton,
  formatClockTime,
  formatDuration,
  formatTokens,
  FROSTED_BASE_CSS,
  openFileInAuxPane,
  renderFileChips,
  renderLangButton,
  shortCwd,
  showToast,
  triggerButtonSpin,
  type ConsumeResetCreditPayload,
  type ModelListPayload,
  type QuotaPayload,
  type QuotaWindow,
  type TelemetryRecord,
  type TelemetrySnapshot,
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
  orchestration_note: "",
  reset_credit_policy: {
    allow_model_auto_use: false,
    min_5h_remaining_percent: 10,
    min_weekly_remaining_percent: 20,
    max_hours_to_weekly_reset: 24,
    min_reset_credits_reserve: 0,
  },
};

const SIDEBAR_CSS = `
${FROSTED_BASE_CSS}
html, body { width: 100%; max-width: 100%; overflow-x: hidden; }
body { padding: 10px; box-sizing: border-box; }
.sb-card {
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 11px; padding: 13px 14px;
  width: 100%; max-width: 100%; box-sizing: border-box; overflow: hidden;
}
.sb-card > * { min-width: 0; }
.sb-head {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 8px 10px; padding-bottom: 9px; border-bottom: 1px solid var(--fg-border);
}
.sb-head-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.sb-head-right {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  margin-left: auto; min-width: 0;
}
.sb-head-divider { width: 1px; height: 14px; background: var(--fg-border); flex: none; }
.sb-head .controls { flex: none; display: inline-flex; align-items: center; gap: 5px; }
.sb-head .btn {
  height: 24px; padding: 0 9px; border-radius: 999px;
  font-size: 11.5px; font-weight: 550; line-height: 1;
}
.sb-head-title { font-size: 12.5px; font-weight: 650; color: var(--fg-text); letter-spacing: -0.01em; }
.sb-meta-groups { display: grid; gap: 6px; }
.sb-group-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  width: 100%; text-align: left;
  padding: 6px 9px; border-radius: 9px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
  font-family: var(--fg-sans); font-size: 11px; cursor: pointer;
  transition: border-color 140ms ease, background 140ms ease;
}
.sb-group-bar:hover { border-color: var(--fg-border-strong); }
.sb-group-bar.is-open {
  border-color: color-mix(in srgb, var(--fg-accent) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 7%, var(--fg-surface-2));
}
.sb-group-main {
  display: flex; align-items: center; flex-wrap: wrap; gap: 5px 6px;
  flex: 1; min-width: 0;
}
.sb-group-label {
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 30px; font-size: 10.5px; font-weight: 650; color: var(--fg-subtle);
  letter-spacing: 0.02em; flex: none;
}
.sb-group-action {
  display: inline-flex; align-items: center; gap: 3px;
  font-size: 10.5px; font-weight: 600; color: var(--fg-subtle); flex: none;
  padding: 2px 6px; border-radius: 999px; background: var(--fg-surface);
  border: 1px solid var(--fg-border); white-space: nowrap;
}
.sb-group-bar.is-open .sb-group-action {
  color: var(--fg-accent);
  border-color: color-mix(in srgb, var(--fg-accent) 40%, var(--fg-border));
}
.sb-quota-chip {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 8px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-text); font-size: 11px; font-weight: 550; line-height: 1.3;
  white-space: nowrap;
}
.sb-quota-chip .mini-ring { width: 12px; height: 12px; flex: none; }
.sb-quota-chip.is-warn { border-color: color-mix(in srgb, var(--fg-warn) 50%, var(--fg-border)); }
.sb-quota-chip.is-err { border-color: color-mix(in srgb, var(--fg-err) 55%, var(--fg-border)); color: var(--fg-err); }
.sb-badge {
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 20px; height: 20px; padding: 0 6px; border-radius: 999px;
  font-size: 11px; font-weight: 600; background: var(--fg-surface-2); color: var(--fg-muted);
}
.phase-pill {
  display: inline-flex; align-items: center; gap: 4px;
  height: 22px; padding: 0 8px; border-radius: 999px;
  font-size: 11px; font-weight: 600; line-height: 1;
}
.sb-view-toggle {
  display: inline-flex; align-items: center; gap: 2px; padding: 2px;
  border-radius: 999px; background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.sb-view-btn {
  height: 20px; padding: 0 8px; border: 1px solid transparent; border-radius: 999px;
  background: transparent; color: var(--fg-muted);
  font-family: var(--fg-sans); font-size: 10.5px; font-weight: 600; line-height: 1;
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
  color: var(--fg-accent); font-family: var(--fg-sans); font-size: 11px; font-weight: 550; line-height: 1.35;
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
  font-size: 10px; font-weight: 650; flex: none;
  background: color-mix(in srgb, var(--fg-accent) 14%, var(--fg-surface));
  color: var(--fg-accent);
}
.sb-tip-idx { font-size: 10px; color: var(--fg-subtle); flex: none; }
.sb-dot-pulse { animation: sb-pulse 1.5s ease-in-out infinite; }
@keyframes sb-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.35; } }

.ctx-pill {
  display: inline-flex; align-items: center; gap: 4px;
  height: 24px; padding: 0 9px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-text); font-family: var(--fg-sans); font-size: 11.5px; font-weight: 550; line-height: 1;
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
.ctx-pill-sub { font-size: 10.5px; color: var(--fg-subtle); font-weight: 500; }
.ctx-pill.is-warn { border-color: color-mix(in srgb, var(--fg-warn) 50%, var(--fg-border)); }
.ctx-pill.is-err { border-color: color-mix(in srgb, var(--fg-err) 55%, var(--fg-border)); color: var(--fg-err); }

.sb-status-bar {
  display: flex; align-items: center; flex-wrap: wrap; gap: 5px 6px;
  width: 100%; text-align: left;
  padding: 7px 9px; border-radius: 9px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
  font-family: var(--fg-sans); font-size: 11px; cursor: pointer;
  transition: border-color 140ms ease, background 140ms ease;
}
.sb-status-bar:hover { border-color: var(--fg-border-strong); }
.sb-status-label { font-size: 11px; font-weight: 600; color: var(--fg-subtle); margin-right: 1px; }
.sb-chip {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 8px; border-radius: 999px;
  font-size: 11px; font-weight: 550; line-height: 1.35;
  background: var(--fg-surface); border: 1px solid var(--fg-border); color: var(--fg-text);
  max-width: 100%; overflow-wrap: anywhere;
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
  font-weight: 600;
}

.sb-drawer {
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px;
  padding: 11px 12px; border-radius: 10px;
  border: 1px solid var(--fg-border-strong);
  background: color-mix(in srgb, var(--fg-surface-2) 65%, var(--fg-surface));
}
.sb-drawer-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.sb-drawer-title { font-size: 12px; font-weight: 650; color: var(--fg-text); display: inline-flex; align-items: center; gap: 6px; }
.sb-drawer-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }

.sb-q-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
.sb-q-box {
  display: grid; gap: 5px; padding: 8px 9px; border-radius: 8px;
  background: var(--fg-surface); border: 1px solid var(--fg-border); min-width: 0;
}
.sb-q-top { display: flex; justify-content: space-between; align-items: baseline; gap: 6px; font-size: 11.5px; }
.sb-q-name { color: var(--fg-muted); font-weight: 600; }
.sb-q-rem { color: var(--fg-text); font-weight: 700; }
.sb-q-bar { height: 5px; border-radius: 999px; overflow: hidden; background: var(--fg-surface-2); }
.sb-q-fill { height: 100%; border-radius: inherit; transition: width 260ms ease; }
.sb-q-fill.q-ok { background: var(--fg-ok); }
.sb-q-fill.q-warn { background: var(--fg-warn); }
.sb-q-fill.q-err { background: var(--fg-err); }
.sb-q-foot { display: flex; justify-content: space-between; gap: 6px; font-size: 10.5px; color: var(--fg-subtle); flex-wrap: wrap; }

.sb-credit-row {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
  padding: 8px 9px; border-radius: 8px; background: var(--fg-surface); border: 1px solid var(--fg-border);
}
.sb-confirm-bar {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
  padding: 8px 9px; border-radius: 8px;
  border: 1px solid color-mix(in srgb, var(--fg-warn) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
  font-size: 11.5px; color: var(--fg-text);
}

.sb-seg {
  display: inline-grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 3px;
  border-radius: 9px; background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.sb-seg-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  border: 1px solid transparent; border-radius: 7px; padding: 5px 10px;
  font-family: var(--fg-sans); font-size: 11.5px; font-weight: 600;
  background: transparent; color: var(--fg-muted); cursor: pointer;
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
  font-size: 10px; font-weight: 550; padding: 0 5px; border-radius: 999px;
  background: color-mix(in srgb, var(--fg-ok) 14%, transparent); color: var(--fg-ok);
}
.sb-desc { font-size: 11px; color: var(--fg-subtle); line-height: 1.45; }

.sb-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.sb-form-grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(105px, 1fr)); gap: 7px; }
.sb-field { display: grid; gap: 4px; min-width: 0; }
.sb-field label { font-size: 11px; color: var(--fg-muted); font-weight: 550; }
.sb-input, .sb-select {
  width: 100%; min-width: 0; box-sizing: border-box;
  height: 28px; padding: 0 8px; border-radius: 7px;
  border: 1px solid var(--fg-border); background: var(--fg-surface); color: var(--fg-text);
  font-size: 11.5px; font-family: inherit;
}
.sb-input:focus, .sb-select:focus { outline: none; border-color: var(--fg-accent); }
.sb-check {
  display: flex; align-items: center; gap: 7px; font-size: 11.5px; color: var(--fg-text);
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
.sb-title { font-size: 14px; font-weight: 650; color: var(--fg-text); letter-spacing: -0.01em; }
.sb-meta { font-size: 11.5px; color: var(--fg-muted); flex: none; white-space: nowrap; }
.sb-prompt {
  font-size: 12px; line-height: 1.48; color: var(--fg-muted);
  white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
}

.dot-progress { display: flex; align-items: center; gap: 6px; padding: 2px 0; min-width: 0; }
.dot-pill {
  height: 6px; border-radius: 999px; background: var(--fg-text); opacity: 0.78;
  transition: width 280ms cubic-bezier(.22,1,.36,1), background 200ms ease;
}
.dot-pill.is-done { background: var(--fg-ok); opacity: 0.86; }
.dot-pill.is-failed { background: var(--fg-err); opacity: 0.86; }
.dot-ticks { display: flex; flex: 1; justify-content: space-between; align-items: center; gap: 4px; }
.dot-tick { width: 3.5px; height: 3.5px; border-radius: 50%; background: var(--fg-border-strong); }

.step-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px; }
.step-item {
  display: flex; align-items: flex-start; gap: 8px; min-width: 0;
  padding: 6px 8px; border-radius: 8px;
  font-size: 12px; line-height: 1.45; color: var(--fg-muted);
  transition: background 160ms ease, color 160ms ease;
}
.step-item.is-active { background: var(--fg-surface-2); color: var(--fg-text); font-weight: 550; }
.step-icon { width: 15px; height: 15px; flex: none; display: grid; place-items: center; margin-top: 2px; }
.step-icon.is-pulse { animation: sb-pulse 1.5s ease-in-out infinite; }
@keyframes sb-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.42; } }
.step-label {
  flex: 1; min-width: 0;
  white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
}
.step-time { flex: none; white-space: nowrap; font-size: 10.5px; margin-top: 2px; }

.sb-files { display: grid; gap: 6px; padding-top: 2px; }
.sb-files-title { font-size: 11px; font-weight: 600; color: var(--fg-subtle); }
.sb-err {
  padding: 8px 10px; border-radius: var(--fg-radius-sm);
  background: color-mix(in srgb, var(--fg-err) 10%, transparent);
  color: var(--fg-err); font-size: 11.5px; overflow-wrap: anywhere;
}
.sb-foot {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 4px 8px;
  padding-top: 9px; border-top: 1px solid var(--fg-border);
  font-size: 11.5px; color: var(--fg-subtle); min-width: 0;
}
.sb-foot-cwd { min-width: 0; overflow-wrap: anywhere; text-align: right; }
.sb-scope-select {
  max-width: 145px; height: 24px; padding: 0 6px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-muted); font-size: 11px; font-weight: 550; cursor: pointer;
}
.sb-scope-select:focus { outline: none; border-color: var(--fg-accent); }
`;

const style = document.createElement("style");
style.textContent = SIDEBAR_CSS;
document.head.append(style);

const root = document.getElementById("app") as HTMLDivElement;
const app = new App({ name: "Codex Status", version: "2.3.0" }, {});

let snapshot: TelemetrySnapshot | null = null;
let quotaData: QuotaPayload | null = null;
let prefsData: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let draftPrefs: UserPrefsPayload = structuredClone(DEFAULT_PREFS);
let modelList: ModelListPayload["models"] = [];
const REDEEM_KEY_STORAGE = "codex_mcp_pending_redeem_key";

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

let activeDrawer: "quota" | "model" | null = null;
let confirmResetOpen = false;
let redeemingCredit = false;
let pendingRedeemKey: string | null = loadPendingRedeemKey();
let orb: ParticleOrb | null = null;
let liveStartMono: number | null = null;
let liveCallId: string | null = null;
let livePhase: OrbState = "idle";
let currentCwd = "";
let currentThreadId = "";
let lastRenderSig = "";
let prefsReqSeq = 0;
let telemetryReqSeq = 0;
let prefsLoading = false;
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
let telemetryViewMode: TelemetryViewMode = "all";
let hasUserToggledView = false;
let hasAppliedDefaultView = false;
let runningTipIndex = Math.floor(Math.random() * 9);
let lastBannerSig = "";
let displayedRecord: TelemetryRecord | null = null;
let currentSessionKey: string | null = null;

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
      `This conversation follows Codex Monitor global defaults. Read effective settings via codex_list_models(session_key="${key}"). Always pass session_key="${key}" to codex_list_models, codex_ask, codex_run_task, codex_start_task, codex_review, codex_generate_image, and codex_open_status in this conversation.`,
    ].join("\n");
  }
  if (!p.codex_enabled) {
    return [
      `[Codex Session Config | session_key=${key}]`,
      `codex_enabled=false | ${trackClause}`,
      `This conversation has disabled Codex. Do NOT call any Codex execution tools; complete all tasks locally on Antigravity. If you call codex_list_models or codex_open_status, pass session_key="${key}".`,
    ].join("\n");
  }
  const strat = p.delegation_strategy === "codex_first" ? "codex_first" : "balanced";
  const modelSummary =
    p.mode === "manual"
      ? `mode=manual | model=${p.manual_model || "gpt-6.2-sol"} | effort=${p.manual_reasoning_effort || "medium"}`
      : `mode=auto | primary=${p.auto_primary_model} | review=${p.auto_review_model || "same"} | stages(plan=${p.auto_effort_by_stage.plan}, execute=${p.auto_effort_by_stage.execute}, review=${p.auto_effort_by_stage.review})`;
  const noteLine = p.orchestration_note ? `\nnote=${p.orchestration_note}` : "";
  return [
    `[Codex Session Config | session_key=${key}]`,
    `codex_enabled=true | strategy=${strat} | ${trackClause} | ${modelSummary}${noteLine}`,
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
    orchestration_note: src.orchestration_note ?? "",
    reset_credit_policy: {
      allow_model_auto_use: Boolean(src.reset_credit_policy?.allow_model_auto_use),
      min_5h_remaining_percent: Number(src.reset_credit_policy?.min_5h_remaining_percent ?? 10),
      min_weekly_remaining_percent: Number(src.reset_credit_policy?.min_weekly_remaining_percent ?? 20),
      max_hours_to_weekly_reset: Number(src.reset_credit_policy?.max_hours_to_weekly_reset ?? 24),
      min_reset_credits_reserve: Number(src.reset_credit_policy?.min_reset_credits_reserve ?? 0),
    },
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
  return (
    draftPrefs.codex_enabled !== prefsData.codex_enabled ||
    draftPrefs.delegation_strategy !== prefsData.delegation_strategy ||
    draftPrefs.mode !== prefsData.mode ||
    draftPrefs.manual_model !== prefsData.manual_model ||
    draftPrefs.manual_reasoning_effort !== prefsData.manual_reasoning_effort ||
    draftPrefs.auto_primary_model !== prefsData.auto_primary_model ||
    draftPrefs.auto_review_model !== prefsData.auto_review_model ||
    draftPrefs.auto_effort_by_stage.plan !== prefsData.auto_effort_by_stage.plan ||
    draftPrefs.auto_effort_by_stage.execute !== prefsData.auto_effort_by_stage.execute ||
    draftPrefs.auto_effort_by_stage.review !== prefsData.auto_effort_by_stage.review ||
    draftPrefs.block_high_cost_models !== prefsData.block_high_cost_models ||
    draftPrefs.orchestration_note !== prefsData.orchestration_note
  );
}

function renderEffectiveStatusBar(): void {
  const host = document.getElementById("sb-status-bar-host");
  if (!host) return;
  const isCustom = Boolean(prefsData.has_session_override);
  const isEnabled = prefsData.codex_enabled !== false;
  const scopeLabel = isCustom ? t("sbSessionScopeCustom") : t("sbSessionScopeGlobal");
  const switchChip = isEnabled
    ? `<span class="sb-chip is-on"><span class="sb-chip-dot"></span>${escapeHtml(t("sbStatusSwitchOn"))}</span>`
    : `<span class="sb-chip is-off"><span class="sb-chip-dot"></span>${escapeHtml(t("sbStatusSwitchOff"))}</span>`;

  let detailChips = "";
  if (isEnabled) {
    const stratLabel =
      prefsData.delegation_strategy === "codex_first" ? t("sbDelegationCodexFirst") : t("sbDelegationBalanced");
    const reasoningLabel =
      prefsData.mode === "manual"
        ? t("sbStatusReasoningManual", {
            model: shortModelName(prefsData.manual_model),
            effort: prefsData.manual_reasoning_effort || "medium",
          })
        : t("sbStatusReasoningAuto", {
            model: shortModelName(prefsData.auto_primary_model),
            efforts: `${prefsData.auto_effort_by_stage.plan}/${prefsData.auto_effort_by_stage.execute}/${prefsData.auto_effort_by_stage.review}`,
          });
    detailChips = `
      <span class="sb-chip">${escapeHtml(t("sbStatusStrategy", { strategy: stratLabel }))}</span>
      <span class="sb-chip">${escapeHtml(reasoningLabel)}</span>`;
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
      <span class="sb-chip ${isCustom ? "is-custom" : "is-muted"}">${escapeHtml(scopeLabel)}</span>
      ${detailChips}
      ${dirtyChip}
    </span>
    <span class="sb-group-action">${escapeHtml(actionLabel)}</span>
  </button>`;
}

function renderHeaderPills(): void {
  const el = document.getElementById("sb-quota-bar-host");
  if (!el) return;
  const parts: string[] = [];

  if (quotaData?.available) {
    if (quotaData.primary) {
      const used = quotaData.primary.used_percent;
      const rem = quotaData.primary.remaining_percent;
      const tone = quotaTone(used);
      parts.push(
        `<span class="sb-quota-chip ${tone.pillCls}" title="${escapeHtml(t("quota5h"))}">
          ${miniRingSvg(rem, tone.color)}<span class="mono tabular">${rem}%</span><span class="ctx-pill-sub mono">5h</span>
        </span>`,
      );
    }
    if (quotaData.secondary) {
      const used = quotaData.secondary.used_percent;
      const rem = quotaData.secondary.remaining_percent;
      const tone = quotaTone(used);
      parts.push(
        `<span class="sb-quota-chip ${tone.pillCls}" title="${escapeHtml(t("quotaWeekly"))}">
          ${miniRingSvg(rem, tone.color)}<span class="mono tabular">${rem}%</span><span class="ctx-pill-sub mono">7d</span>
        </span>`,
      );
    }
    const credits = quotaData.reset_credits_available ?? 0;
    parts.push(
      `<span class="sb-quota-chip" title="${escapeHtml(t("sbQuotaDrawerTitle"))}">
        <span>${escapeHtml(t("sbPillCredits", { n: credits }))}</span>
      </span>`,
    );
  } else {
    parts.push(
      `<span class="sb-quota-chip">
        ${ICONS.gauge}<span>${escapeHtml(t("quotaTitle"))}</span>
      </span>`,
    );
  }

  const actionLabel = activeDrawer === "quota" ? t("sbGroupActionClose") : t("sbGroupActionDetails");
  el.innerHTML = `<button type="button" class="sb-group-bar ${activeDrawer === "quota" ? "is-open" : ""}" data-drawer="quota" title="${escapeHtml(t("sbQuotaDrawerTitle"))}">
    <span class="sb-group-main">
      <span class="sb-group-label">${escapeHtml(t("sbQuotaGroupLabel"))}</span>
      ${parts.join("")}
    </span>
    <span class="sb-group-action">${escapeHtml(actionLabel)}</span>
  </button>`;
  renderEffectiveStatusBar();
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
  if (!activeDrawer) {
    host.innerHTML = "";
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
      if (q.primary) boxes.push(renderQuotaWindowBox(t("quota5h"), q.primary, true));
      if (q.secondary) boxes.push(renderQuotaWindowBox(t("quotaWeekly"), q.secondary, false));
      const planBadge = q.plan_type ? `<span class="sb-badge">${escapeHtml(String(q.plan_type).toUpperCase())}</span>` : "";
      bodyHtml = `
        <div class="sb-q-grid">${boxes.join("")}</div>
        <div class="sb-credit-row">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${planBadge}
            <span class="mono tabular" style="font-size:12px;font-weight:600;">${escapeHtml(t("quotaCredits", { n: credits }))}</span>
          </div>
          <button type="button" class="btn btn-subtle" id="sb-open-redeem" ${(credits <= 0 && !pendingRedeemKey) || redeemingCredit ? "disabled" : ""}>
            <span>${escapeHtml(redeemingCredit ? t("sbUsingCredit") : t("sbUseResetCredit"))}</span>
          </button>
        </div>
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
        <div class="sb-divider"></div>
        <div class="sb-drawer-title">${escapeHtml(t("sbAutoCreditTitle"))}</div>
        <label class="sb-check">
          <input type="checkbox" id="sb-auto-credit-chk" ${pol.allow_model_auto_use ? "checked" : ""} />
          <span>${escapeHtml(t("sbAutoCreditEnable"))}</span>
        </label>
        <div class="sb-desc">${escapeHtml(t("sbAutoCreditAndHint"))}</div>
        <div class="sb-form-grid">
          <div class="sb-field">
            <label for="sb-cond-5h">${escapeHtml(t("sbCond5hRem"))}</label>
            <input id="sb-cond-5h" class="sb-input mono tabular" type="number" min="0" max="100" step="1" value="${pol.min_5h_remaining_percent}" />
          </div>
          <div class="sb-field">
            <label for="sb-cond-7d">${escapeHtml(t("sbCondWeeklyRem"))}</label>
            <input id="sb-cond-7d" class="sb-input mono tabular" type="number" min="0" max="100" step="1" value="${pol.min_weekly_remaining_percent}" />
          </div>
          <div class="sb-field">
            <label for="sb-cond-hours">${escapeHtml(t("sbCondWeeklyHours"))}</label>
            <input id="sb-cond-hours" class="sb-input mono tabular" type="number" min="0" max="168" step="0.5" value="${pol.max_hours_to_weekly_reset}" />
          </div>
          <div class="sb-field">
            <label for="sb-cond-reserve">${escapeHtml(t("sbCondReserve"))}</label>
            <input id="sb-cond-reserve" class="sb-input mono tabular" type="number" min="0" max="20" step="1" value="${pol.min_reset_credits_reserve}" />
          </div>
        </div>
        <div class="sb-form-foot">
          <button type="button" class="btn btn-primary" id="sb-save-credit-policy">${escapeHtml(t("sbSavePolicy"))}</button>
        </div>
      `;
    }

    host.innerHTML = `<div class="sb-drawer">
      <div class="sb-drawer-head">
        <span class="sb-drawer-title">${ICONS.gauge}<span>${escapeHtml(t("sbQuotaDrawerTitle"))}</span></span>
        <div class="sb-drawer-actions">
          <button type="button" class="btn btn-subtle" id="sb-refresh-quota">${ICONS.refresh}<span>${escapeHtml(t("refresh"))}</span></button>
          <button type="button" class="btn btn-subtle" data-close-drawer>${escapeHtml(t("sbClose"))}</button>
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
  const isEnabled = draftPrefs.codex_enabled !== false;
  const savedEnabled = prefsData.codex_enabled !== false;
  const savedCodexFirst = prefsData.delegation_strategy === "codex_first";
  const savedManual = prefsData.mode === "manual";
  const liveTag = (isLive: boolean, isSelected: boolean): string =>
    isLive && !isSelected ? `<span class="sb-seg-live">${escapeHtml(t("sbEffectiveTag"))}</span>` : "";
  const activeMark = (selected: boolean): string => (selected ? `<span aria-hidden="true">✓</span>` : "");
  const maxFiles = draftPrefs.routing_policy?.track_s?.max_files ?? 2;
  const maxLines = draftPrefs.routing_policy?.track_s?.max_changed_lines ?? 80;
  const isCustomSession = Boolean(prefsData.has_session_override);
  const scopeBadge = isCustomSession ? t("sbSessionScopeCustom") : t("sbSessionScopeGlobal");
  const scopeHint = isCustomSession ? t("sbSessionCustomHint") : t("sbSessionGlobalHint");

  const strategyAndModelHtml = isEnabled
    ? `
      <div class="sb-desc">${escapeHtml(t("sbCodexEnabledHint"))}</div>
      <div class="sb-divider"></div>
      <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbDelegationTitle"))}</div>
      <div class="sb-seg">
        <button type="button" class="sb-seg-btn ${!isCodexFirst ? "is-active" : ""}" data-set-strategy="balanced">${activeMark(!isCodexFirst)}<span>${escapeHtml(t("sbDelegationBalanced"))}</span>${liveTag(savedEnabled && !savedCodexFirst, !isCodexFirst)}</button>
        <button type="button" class="sb-seg-btn ${isCodexFirst ? "is-active" : ""}" data-set-strategy="codex_first">${activeMark(isCodexFirst)}<span>${escapeHtml(t("sbDelegationCodexFirst"))}</span>${liveTag(savedEnabled && savedCodexFirst, isCodexFirst)}</button>
      </div>
      <div class="sb-desc">${escapeHtml(isCodexFirst ? t("sbDelegationCodexFirstDesc", { files: maxFiles, lines: maxLines }) : t("sbDelegationBalancedDesc", { files: maxFiles, lines: maxLines }))}</div>
      <div class="sb-divider"></div>
      <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbModelControlTitle"))}</div>
      <div class="sb-seg">
        <button type="button" class="sb-seg-btn ${!isManual ? "is-active" : ""}" data-set-mode="auto">${activeMark(!isManual)}<span>${escapeHtml(t("sbModeAuto"))}</span>${liveTag(savedEnabled && !savedManual, !isManual)}</button>
        <button type="button" class="sb-seg-btn ${isManual ? "is-active" : ""}" data-set-mode="manual">${activeMark(isManual)}<span>${escapeHtml(t("sbModeManual"))}</span>${liveTag(savedEnabled && savedManual, isManual)}</button>
      </div>
      ${modeFieldsHtml}`
    : `<div class="sb-desc" style="color:var(--fg-warn);">${escapeHtml(t("sbCodexDisabledDesc"))}</div>`;

  host.innerHTML = `<div class="sb-drawer">
    <div class="sb-drawer-head">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
        <span class="sb-drawer-title">${escapeHtml(t("sbModelDrawerTitle"))}</span>
        <span class="sb-chip ${isCustomSession ? "is-custom" : "is-muted"}" style="font-size:10.5px;padding:1px 7px;">${escapeHtml(scopeBadge)}</span>
      </div>
      <div class="sb-drawer-actions">
        <button type="button" class="btn btn-subtle" data-close-drawer>${escapeHtml(t("sbClose"))}</button>
      </div>
    </div>
    <div class="sb-desc">${escapeHtml(scopeHint)}</div>
    <div class="sb-desc" style="font-weight:600;color:var(--fg-muted);">${escapeHtml(t("sbCodexSwitchTitle"))}</div>
    <div class="sb-seg">
      <button type="button" class="sb-seg-btn ${isEnabled ? "is-active" : ""}" data-set-enabled="true">${activeMark(isEnabled)}<span>${escapeHtml(t("sbCodexEnableBtn"))}</span>${liveTag(savedEnabled, isEnabled)}</button>
      <button type="button" class="sb-seg-btn ${!isEnabled ? "is-active is-warn-tone" : ""}" data-set-enabled="false">${activeMark(!isEnabled)}<span>${escapeHtml(t("sbCodexDisableBtn"))}</span>${liveTag(!savedEnabled, !isEnabled)}</button>
    </div>
    ${strategyAndModelHtml}
    <div class="sb-form-foot" style="gap:8px;flex-wrap:wrap;">
      ${isCustomSession || contextClearPending ? `<button type="button" class="btn btn-subtle" id="sb-reset-session-prefs" ${prefsLoading || prefsLoadFailed || Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("sbResetSessionPrefs"))}</button>` : ""}
      <button type="button" class="btn btn-primary" id="sb-save-model-prefs" ${prefsLoading || prefsLoadFailed || Boolean(inFlightSessionSave) ? "disabled" : ""}>${escapeHtml(t("sbSaveSessionPolicy"))}</button>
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
          <span class="sb-head-title">${escapeHtml(t("sidebarHeader"))}</span>
          <span class="sb-badge mono tabular" id="sb-count">0</span>
          <span class="phase-pill" id="sb-phase"></span>
        </div>
        <div class="sb-head-right">
          <div class="sb-view-toggle" role="group" aria-label="Telemetry scope">
            <button type="button" class="sb-view-btn ${telemetryViewMode === "session" ? "is-active" : ""}" data-view-mode="session" aria-pressed="${telemetryViewMode === "session"}" title="${escapeHtml(t("sbViewSessionTitle"))}">${escapeHtml(t("sbViewSession"))}</button>
            <button type="button" class="sb-view-btn ${telemetryViewMode === "all" ? "is-active" : ""}" data-view-mode="all" aria-pressed="${telemetryViewMode === "all"}" title="${escapeHtml(t("sbViewAllTitle"))}">${escapeHtml(t("sbViewAll"))}</button>
          </div>
          <span class="sb-head-divider" aria-hidden="true"></span>
          <div class="controls" aria-label="${escapeHtml(t("sbToolsGroupLabel"))}">
            <button type="button" class="btn btn-subtle" id="sb-copy-thread" title="${escapeHtml(t("sbCopyThreadTitle"))}" hidden>${ICONS.copy}<span>${escapeHtml(t("sbCopyThreadShort"))}</span></button>
            ${renderLangButton()}
          </div>
        </div>
      </div>
      <div class="sb-meta-groups">
        <div id="sb-quota-bar-host"></div>
        <div id="sb-status-bar-host"></div>
      </div>
      <div id="sb-drawer-host"></div>
      <div id="sb-view-banner-host"></div>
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
  const sig = isRunning
    ? `run:${runningTipIndex}`
    : `idle:${telemetryViewMode}:${Boolean(currentSessionKey)}`;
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

  if (telemetryViewMode === "all") {
    bannerHost.innerHTML = `<div class="sb-view-banner"><span class="sb-view-banner-main"><span class="sb-chip-dot"></span><span>${escapeHtml(t("sbAllLiveBanner"))}</span></span></div>`;
  } else if (currentSessionKey) {
    bannerHost.innerHTML = `<div class="sb-view-banner is-session-bound"><span class="sb-view-banner-main"><span class="sb-chip-dot"></span><span>${escapeHtml(t("sbSessionBoundBanner"))}</span></span></div>`;
  } else {
    bannerHost.innerHTML = `<div class="sb-view-banner is-session-unbound"><span class="sb-view-banner-main"><span class="sb-chip-dot"></span><span>${escapeHtml(t("sbSessionUnboundBanner"))}</span></span></div>`;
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

function renderRecord(rec: TelemetryRecord | null, isRunning: boolean, force = false): void {
  renderStatusBanner(isRunning);
  const canMessage = Boolean(app.getHostCapabilities()?.message);
  const isOwnedByCurrentSession = Boolean(rec && currentSessionKey && rec.session_key === currentSessionKey);
  const sig = rec
    ? JSON.stringify([
        telemetryViewMode,
        currentSessionKey || "",
        isOwnedByCurrentSession,
        isRunning,
        rec.call_id,
        rec.status,
        rec.model,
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
      ]);
  if (!force && sig === lastRenderSig) {
    if (isRunning && rec) {
      liveStartMono = performance.now() - (rec.elapsed_ms || 0);
    }
    return;
  }
  lastRenderSig = sig;

  const cardEl = document.getElementById("sb-card");
  const countEl = document.getElementById("sb-count");
  const phaseEl = document.getElementById("sb-phase");
  const copyBtn = document.getElementById("sb-copy-thread") as HTMLButtonElement | null;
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
    if (countEl) countEl.textContent = "0";
    if (phaseEl) {
      phaseEl.hidden = false;
      phaseEl.textContent = t("phaseIdle");
      phaseEl.style.color = "var(--fg-muted)";
      phaseEl.style.background = "var(--fg-surface-2)";
    }
    if (titleEl) titleEl.textContent = t("orbIdle");
    if (metaEl) metaEl.textContent = "";
    if (promptEl) {
      promptEl.title = "";
      if (telemetryViewMode === "all") {
        promptEl.textContent = t("sbAllIdleNoCall");
      } else if (!prefsData.codex_enabled) {
        promptEl.textContent = t("sbCodexDisabledDesc");
      } else if (currentSessionKey) {
        promptEl.textContent = t("sbSessionIdleNoCall");
      } else {
        promptEl.textContent = canMessage ? t("sbSessionUnboundHint") : t("sbSessionUnboundHostHint");
      }
    }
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

  if (countEl) countEl.textContent = String(steps.length || (isRunning ? 1 : 0));
  if (phaseEl) {
    if (isRunning) {
      phaseEl.hidden = false;
      phaseEl.textContent = phaseBadgeLabel(phase);
      phaseEl.style.color = tone;
      phaseEl.style.background = `color-mix(in srgb, ${tone} 12%, transparent)`;
    } else {
      phaseEl.hidden = true;
    }
  }

  const trackLabel =
    rec.execution_track === "escalated"
      ? t("trackEscalated")
      : rec.execution_track === "dual_plan"
        ? t("trackDualPlan")
        : rec.execution_track === "direct"
          ? t("trackDirect")
          : "";

  const sourceLabel =
    telemetryViewMode === "all"
      ? !rec.session_key
        ? t("sbSourceUnbound")
        : isOwnedByCurrentSession
          ? t("sbSourceThisChat")
          : t("sbSourceOtherChat")
      : "";

  if (isRunning) {
    liveCallId = rec.call_id;
    liveStartMono = performance.now() - (rec.elapsed_ms || 0);
    const elapsed = formatDuration(rec.elapsed_ms || 0);
    const pct = Math.min(92, 16 + steps.length * 14);
    if (titleEl) titleEl.textContent = phaseTitle(phase, elapsed);
    if (metaEl) metaEl.textContent = [sourceLabel, trackLabel, rec.model || "codex", `${pct}%`].filter(Boolean).join(" · ");
    if (progEl) {
      const ticks = 12;
      const done = Math.max(1, Math.round((pct / 100) * ticks));
      progEl.innerHTML = `<div class="dot-progress">
        <div class="dot-pill shimmer-bar" style="width:${Math.max(18, Math.round(pct * 0.52))}%;background:${tone};opacity:0.94;"></div>
        <div class="dot-ticks">${Array.from(
          { length: ticks },
          (_, i) => `<span class="dot-tick" style="${i < done ? `background:${tone};opacity:0.7;` : ""}"></span>`,
        ).join("")}</div>
      </div>`;
    }
  } else {
    liveStartMono = null;
    liveCallId = null;
    if (titleEl) titleEl.textContent = phaseTitle(phase, "");
    if (metaEl) metaEl.textContent = [sourceLabel, trackLabel, rec.model || "codex", formatDuration(rec.duration_ms)].filter(Boolean).join(" · ");
    if (progEl) {
      progEl.innerHTML = `<div class="dot-progress">
        <div class="dot-pill ${phase === "completed" ? "is-done" : "is-failed"}" style="width:100%"></div>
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
    const right =
      telemetryViewMode === "session" && isRunning && rec.job_id && isOwnedByCurrentSession
        ? `<button type="button" class="btn btn-danger" data-cancel="${escapeHtml(rec.job_id)}">${escapeHtml(t("cancel"))}</button>`
        : `<span class="sb-foot-cwd">${escapeHtml(shortCwd(rec.cwd))}</span>`;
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
    renderRecord(activeCalls[0], true, force);
    return;
  }
  renderRecord(historyCalls[0] || null, false, force);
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
  }
}

function syncDraftFromDom(): void {
  if (activeDrawer === "quota") {
    const chk = document.getElementById("sb-auto-credit-chk") as HTMLInputElement | null;
    if (chk) draftPrefs.reset_credit_policy.allow_model_auto_use = chk.checked;
    const v5 = (document.getElementById("sb-cond-5h") as HTMLInputElement | null)?.value;
    if (v5 !== undefined && v5 !== "" && Number.isFinite(Number(v5))) {
      draftPrefs.reset_credit_policy.min_5h_remaining_percent = Number(v5);
    }
    const v7 = (document.getElementById("sb-cond-7d") as HTMLInputElement | null)?.value;
    if (v7 !== undefined && v7 !== "" && Number.isFinite(Number(v7))) {
      draftPrefs.reset_credit_policy.min_weekly_remaining_percent = Number(v7);
    }
    const vh = (document.getElementById("sb-cond-hours") as HTMLInputElement | null)?.value;
    if (vh !== undefined && vh !== "" && Number.isFinite(Number(vh))) {
      draftPrefs.reset_credit_policy.max_hours_to_weekly_reset = Number(vh);
    }
    const vr = (document.getElementById("sb-cond-reserve") as HTMLInputElement | null)?.value;
    if (vr !== undefined && vr !== "" && Number.isFinite(Number(vr))) {
      draftPrefs.reset_credit_policy.min_reset_credits_reserve = Number(vr);
    }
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
      renderHeaderPills();
      if (activeDrawer === "quota" && (force || !isEditingDrawer())) {
        syncDraftFromDom();
        renderDrawer();
      }
    }
  } catch {
    // Ignore transient quota read failures.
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
      if (resetDraft || !activeDrawer) {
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
  options: { accountOnly?: boolean; toastOnSuccess?: string } = {},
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
      } else {
        prefsLoadFailed = false;
        prefsData = normalized;
        if (normalized.session_key) {
          currentSessionKey = normalized.session_key;
        }
        draftPrefs = structuredClone(prefsData);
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
  if (!pendingRedeemKey) {
    savePendingRedeemKey(makeIdempotencyKey());
  }
  redeemingCredit = true;
  renderDrawer();
  try {
    const res = await app.callServerTool({
      name: "codex_app_consume_reset_credit",
      arguments: { idempotency_key: pendingRedeemKey },
    });
    const data = extractStructuredPayload<ConsumeResetCreditPayload>(res);
    if (data?.quota) {
      quotaData = data.quota;
    } else {
      await fetchQuota(true);
    }
    const outcome = data?.outcome || "";
    if (outcome === "reset") {
      savePendingRedeemKey(null);
      showToast(t("sbCreditOutcomeReset"));
    } else if (outcome === "nothingToReset") {
      savePendingRedeemKey(null);
      showToast(t("sbCreditOutcomeNothing"));
    } else if (outcome === "noCredit") {
      savePendingRedeemKey(null);
      showToast(t("sbCreditOutcomeNone"));
    } else if (outcome === "alreadyRedeemed") {
      savePendingRedeemKey(null);
      showToast(t("sbCreditOutcomeAlready"));
    } else {
      showToast(t("refreshFailed"));
    }
  } catch {
    showToast(t("refreshFailed"));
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
});

root.addEventListener("change", (event) => {
  const target = event.target as HTMLInputElement | HTMLSelectElement | null;
  if (!target) return;
  syncDraftFromDom();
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
  } else if (activeDrawer === "model") {
    renderEffectiveStatusBar();
  }
});

root.addEventListener("click", async (event) => {
  const button = (event.target as HTMLElement).closest("button");
  if (!button) return;

  if (button.hasAttribute("data-toggle-lang")) {
    toggleLang();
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
  if (button.dataset.drawer) {
    const next = button.dataset.drawer as "quota" | "model";
    activeDrawer = activeDrawer === next ? null : next;
    confirmResetOpen = false;
    draftPrefs = structuredClone(prefsData);
    renderHeaderPills();
    renderDrawer();
    if (activeDrawer === "quota") void fetchQuota(false);
    if (activeDrawer === "model") {
      void fetchPrefs(true).then(() => {
        if (prefsData.codex_enabled && !modelList.length) void fetchModels(false);
      });
    }
    return;
  }
  if (button.dataset.setEnabled !== undefined) {
    syncDraftFromDom();
    draftPrefs.codex_enabled = button.dataset.setEnabled !== "false";
    renderDrawer();
    if (draftPrefs.codex_enabled && !modelList.length) void fetchModels(true);
    return;
  }
  if (button.hasAttribute("data-close-drawer")) {
    activeDrawer = null;
    confirmResetOpen = false;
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
    confirmResetOpen = true;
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
    const allow = (document.getElementById("sb-auto-credit-chk") as HTMLInputElement | null)?.checked ?? false;
    const raw5h = (document.getElementById("sb-cond-5h") as HTMLInputElement | null)?.value?.trim() ?? "";
    const raw7d = (document.getElementById("sb-cond-7d") as HTMLInputElement | null)?.value?.trim() ?? "";
    const rawHours = (document.getElementById("sb-cond-hours") as HTMLInputElement | null)?.value?.trim() ?? "";
    const rawReserve = (document.getElementById("sb-cond-reserve") as HTMLInputElement | null)?.value?.trim() ?? "";
    if (!raw5h || !raw7d || !rawHours || !rawReserve) {
      showToast(t("sbSaveFailed"));
      return;
    }
    const min5h = Number(raw5h);
    const min7d = Number(raw7d);
    const maxHours = Number(rawHours);
    const reserve = Number(rawReserve);
    if (
      !Number.isFinite(min5h) || min5h < 0 || min5h > 100 ||
      !Number.isFinite(min7d) || min7d < 0 || min7d > 100 ||
      !Number.isFinite(maxHours) || maxHours < 0 || maxHours > 168 ||
      !Number.isFinite(reserve) || reserve < 0 || reserve > 20
    ) {
      showToast(t("sbSaveFailed"));
      return;
    }
    await savePrefs(
      {
        reset_credit_policy: {
          allow_model_auto_use: allow,
          min_5h_remaining_percent: Math.round(min5h),
          min_weekly_remaining_percent: Math.round(min7d),
          max_hours_to_weekly_reset: maxHours,
          min_reset_credits_reserve: Math.round(reserve),
        },
      },
      { accountOnly: true },
    );
    return;
  }
  if (button.id === "sb-reset-session-prefs") {
    if (prefsLoading || prefsLoadFailed) return;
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
    if (prefsLoading || prefsLoadFailed) return;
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
});

onLangChange(() => mountShell());

window.setInterval(() => {
  if (document.hidden || liveStartMono === null || !liveCallId) return;
  const titleEl = document.getElementById("sb-title");
  if (!titleEl) return;
  const elapsed = formatDuration(performance.now() - liveStartMono);
  titleEl.textContent = phaseTitle(livePhase, elapsed);
}, 250);

window.setInterval(() => {
  if (document.hidden || !liveCallId) return;
  runningTipIndex = (runningTipIndex + 1) % RUNNING_TIP_KEYS.length;
  renderStatusBanner(true);
}, 6000);

window.setInterval(() => {
  if (!document.hidden) void fetchTelemetry();
}, 2500);

window.setInterval(() => {
  if (!document.hidden && prefsData.codex_enabled) void fetchQuota(false);
}, 60000);

window.setInterval(() => {
  if (!document.hidden && !activeDrawer) void fetchPrefs(false);
}, 15000);

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    void fetchTelemetry();
    if (prefsData.codex_enabled) void fetchQuota(false);
    if (!activeDrawer) void fetchPrefs(false);
  }
});

app.ontoolresult = (result) => {
  const data = extractStructuredPayload<
    TelemetrySnapshot & { session_key?: string | null; prefs?: Partial<UserPrefsPayload> }
  >(result);
  if (!data) return;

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

  if ("session_key" in data || data.prefs) {
    const wasLoading = prefsLoading;
    const hasPendingUserSave = Boolean(inFlightSessionSave);
    ++prefsReqSeq;
    prefsLoading = false;
    prefsLoadFailed = false;
    if (data.prefs) {
      prefsData = normalizePrefs(data.prefs);
      if (!hasPendingUserSave && (!activeDrawer || wasLoading || currentSessionKey !== prevKey)) {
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
  }
};

app.onhostcontextchanged = (ctx) => {
  applyThemeFromContext(ctx);
  orb?.redraw();
};

mountShell();
await app.connect();
applyThemeFromContext(app.getHostContext());
orb?.redraw();
renderState(true);
void fetchTelemetry();
void fetchPrefs().then(() => {
  if (prefsData.codex_enabled) {
    void fetchQuota(false);
  }
});
