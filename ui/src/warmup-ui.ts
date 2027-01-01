import type { App } from "@modelcontextprotocol/ext-apps";
import { t } from "./i18n.js";
import { ICONS } from "./icons.js";
import { MCP_TOOLS } from "./tool-names.js";
import {
  escapeHtml,
  extractStructuredPayload,
  extractToolError,
  formatRelativeAge,
  renderExternalSchedulesBanner,
  showToast,
  type AccountPoolPayload,
  type CodexAccountEntry,
  type DailyWarmupConfig,
  type WarmupStatusPayload,
} from "./shared.js";

const WARMUP_TIME_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;
const RELAY_PRESETS = [30, 50, 70] as const;

export const WARMUP_UI_CSS = `
.warmup-body { display: grid; gap: 10px; }
.warmup-block {
  display: grid; gap: 7px; padding-top: 8px;
  border-top: 1px dashed var(--fg-border);
}
.warmup-block:first-child { padding-top: 0; border-top: none; }
.warmup-block.is-muted { opacity: 0.72; }
.warmup-block-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.warmup-block-title-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.warmup-block-title { font-size: 12px; font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.warmup-block-actions { display: inline-flex; align-items: center; gap: 6px; flex: none; }
.warmup-label { font-size: 11px; font-weight: var(--fg-w-semibold); color: var(--fg-muted); }
.warmup-hint { font-size: 11px; line-height: 1.45; color: var(--fg-muted); }
.warmup-slots { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.warmup-slot-pill {
  display: inline-flex; align-items: center; gap: 2px; padding: 2px 5px 2px 6px;
  border-radius: 8px; border: 1px solid var(--fg-border-strong); background: var(--fg-surface-2);
  transition: border-color 120ms ease;
}
.warmup-slot-pill:focus-within { border-color: var(--fg-accent); }
.warmup-time-24h { display: inline-flex; align-items: center; gap: 1px; }
.warmup-time-sel {
  appearance: none; -webkit-appearance: none;
  border: none; border-radius: 4px; background: transparent; color: var(--fg-text);
  font-size: 12px; font-weight: var(--fg-w-semibold); padding: 1px 3px; cursor: pointer; outline: none;
  text-align: center;
}
.warmup-time-sel:hover:not(:disabled), .warmup-time-sel:focus {
  background: color-mix(in srgb, var(--fg-accent) 12%, transparent);
  color: var(--fg-accent);
}
.warmup-time-sel option { background: var(--fg-surface); color: var(--fg-text); }
.warmup-time-sel:disabled { opacity: 0.5; cursor: not-allowed; }
.warmup-time-sep { font-size: 12px; font-weight: var(--fg-w-semibold); color: var(--fg-muted); user-select: none; }
.warmup-slot-del {
  display: inline-flex; align-items: center; justify-content: center;
  width: 18px; height: 18px; border: none; border-radius: 5px;
  background: transparent; color: var(--fg-subtle); cursor: pointer; font-size: 13px; line-height: 1;
}
.warmup-slot-del:hover:not(:disabled) { background: color-mix(in srgb, var(--fg-err) 14%, transparent); color: var(--fg-err); }
.warmup-slot-del:disabled { opacity: 0.35; cursor: not-allowed; }
.warmup-add-btn { height: 24px; padding: 0 8px; font-size: 11px; }
.warmup-run-btn { height: 23px; padding: 0 9px; font-size: 11px; }
.warmup-scope-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.warmup-scope-btn {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 4px 9px; border-radius: 7px; font-size: 11.5px; cursor: pointer;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); color: var(--fg-muted);
  transition: border-color 120ms ease, background 120ms ease, color 120ms ease;
}
.warmup-scope-btn:hover:not(:disabled) { border-color: var(--fg-border-strong); color: var(--fg-text); }
.warmup-scope-btn.is-active {
  color: var(--fg-accent); border-color: color-mix(in srgb, var(--fg-accent) 48%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface)); font-weight: var(--fg-w-semibold);
}
.warmup-scope-btn:disabled { opacity: 0.55; cursor: not-allowed; }
.warmup-scope-tag {
  font-size: 10px; padding: 0 5px; border-radius: 999px; line-height: 1.5;
  background: color-mix(in srgb, var(--fg-muted) 12%, transparent); color: var(--fg-muted);
  font-weight: var(--fg-w-medium);
}
.warmup-scope-btn.is-active .warmup-scope-tag {
  background: color-mix(in srgb, var(--fg-accent) 16%, transparent); color: var(--fg-accent);
}
.warmup-acc-list { display: flex; flex-wrap: wrap; gap: 6px 10px; padding: 2px 2px 0; }
.warmup-acc-chk {
  display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; color: var(--fg-text); cursor: pointer;
}
.warmup-relay-controls {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.warmup-relay-presets-wrap { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.warmup-relay-presets { display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.warmup-preset-btn {
  height: 24px; padding: 0 8px; border-radius: 6px; font-size: 11px; font-family: var(--fg-mono);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); color: var(--fg-muted); cursor: pointer;
}
.warmup-preset-btn:hover:not(:disabled) { border-color: var(--fg-accent); color: var(--fg-accent); }
.warmup-preset-btn.is-active {
  color: var(--fg-accent); border-color: color-mix(in srgb, var(--fg-accent) 48%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 12%, var(--fg-surface)); font-weight: var(--fg-w-semibold);
}
.warmup-preset-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.warmup-dirty-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
  padding: 6px 9px; border-radius: var(--fg-radius-sm);
  border: 1px solid color-mix(in srgb, var(--fg-accent) 38%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 8%, var(--fg-surface));
}
.warmup-dirty-text { font-size: 11.5px; font-weight: var(--fg-w-medium); color: var(--fg-accent); }
.warmup-dirty-actions { display: inline-flex; align-items: center; gap: 6px; }
.warmup-dirty-btn { height: 24px; padding: 0 10px; font-size: 11.5px; }
.warmup-section { display: grid; gap: 6px; padding-top: 4px; border-top: 1px dashed var(--fg-border); }
.warmup-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; padding-top: 2px; }
.warmup-actions-right { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.warmup-ext-banner {
  display: grid; gap: 4px; padding: 6px 8px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  font-size: 11px; line-height: 1.4; color: var(--fg-muted);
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
`;

export function normalizeWarmupDraft(raw: Partial<DailyWarmupConfig> | null | undefined): DailyWarmupConfig {
  const times = Array.isArray(raw?.times)
    ? Array.from(new Set(raw.times.map((s) => String(s || "").trim()).filter((s) => WARMUP_TIME_RE.test(s)))).sort()
    : [];
  const rawScope = raw?.account_scope;
  const accountScope: DailyWarmupConfig["account_scope"] =
    rawScope === "selected" ? "selected" : rawScope === "active_only" ? "active_only" : "all";
  const rawThresh = Number(raw?.relay_threshold_percent);
  const relayThreshold =
    Number.isFinite(rawThresh) && raw?.relay_threshold_percent !== undefined && raw?.relay_threshold_percent !== null
      ? Math.max(15, Math.min(85, Math.round(rawThresh)))
      : 50;
  return {
    enabled: Boolean(raw?.enabled),
    times: times.length ? times.slice(0, 6) : ["08:00"],
    account_scope: accountScope,
    account_ids: Array.isArray(raw?.account_ids)
      ? Array.from(new Set(raw.account_ids.map((s) => String(s || "").trim()).filter(Boolean)))
      : [],
    relay_enabled: raw?.relay_enabled === undefined ? true : Boolean(raw.relay_enabled),
    relay_threshold_percent: relayThreshold,
  };
}

export function isWarmupDraftDirty(draft: DailyWarmupConfig, saved: DailyWarmupConfig): boolean {
  const a = normalizeWarmupDraft(draft);
  const b = normalizeWarmupDraft(saved);
  if (a.enabled !== b.enabled) return true;
  if (a.account_scope !== b.account_scope) return true;
  if ((a.relay_enabled !== false) !== (b.relay_enabled !== false)) return true;
  if ((a.relay_threshold_percent ?? 50) !== (b.relay_threshold_percent ?? 50)) return true;
  if (a.times.join(",") !== b.times.join(",")) return true;
  if (a.account_scope === "selected") {
    const aIds = [...a.account_ids].sort().join(",");
    const bIds = [...b.account_ids].sort().join(",");
    if (aIds !== bIds) return true;
  }
  return false;
}

export function renderWarmupTime24hControl(
  slot: string,
  attrName: string,
  attrVal: string,
  idx: number,
  disabled: boolean,
): string {
  const m = WARMUP_TIME_RE.exec(String(slot || "").trim());
  const hh = m ? m[1] : "08";
  const mm = m ? m[2] : "00";
  const hourOpts = Array.from({ length: 24 }, (_, h) => {
    const val = String(h).padStart(2, "0");
    return `<option value="${val}"${val === hh ? " selected" : ""}>${val}</option>`;
  }).join("");
  const minuteSet = new Set<string>(["00", "05", "10", "15", "20", "25", "30", "35", "40", "45", "50", "55"]);
  minuteSet.add(mm);
  const minuteOpts = Array.from(minuteSet)
    .sort()
    .map((val) => `<option value="${val}"${val === mm ? " selected" : ""}>${val}</option>`)
    .join("");
  const attrPair = attrVal ? `${attrName}="${escapeHtml(attrVal)}"` : attrName;
  const dis = disabled ? " disabled" : "";
  return `<span class="warmup-time-24h" ${attrPair} data-slot-idx="${idx}">
    <select class="warmup-time-sel mono tabular" data-time-part="hh" aria-label="24h hour"${dis}>${hourOpts}</select><span class="warmup-time-sep mono">:</span><select class="warmup-time-sel mono tabular" data-time-part="mm" aria-label="minute"${dis}>${minuteOpts}</select>
  </span>`;
}

export function collectTime24hValues(
  container: ParentNode,
  selector: string,
): { values: string[]; found: number; invalid: boolean } {
  const nodes = Array.from(container.querySelectorAll<HTMLElement>(selector));
  let invalid = false;
  const values: string[] = [];
  for (const node of nodes) {
    let val = "";
    if (node instanceof HTMLInputElement) {
      val = (node.value || "").trim();
    } else {
      const hh = node.querySelector<HTMLSelectElement>('[data-time-part="hh"]')?.value?.trim() || "";
      const mm = node.querySelector<HTMLSelectElement>('[data-time-part="mm"]')?.value?.trim() || "";
      val = hh && mm ? `${hh}:${mm}` : "";
    }
    if (!WARMUP_TIME_RE.test(val)) {
      invalid = true;
    } else if (!values.includes(val)) {
      values.push(val);
    }
  }
  return { values, found: nodes.length, invalid };
}

export function collectWarmupDraftFromDom(
  container: ParentNode,
  prefix: "sb" | "d",
  base: DailyWarmupConfig,
): { draft: DailyWarmupConfig; invalidTime: boolean; invalidThreshold: boolean } {
  const collected = collectTime24hValues(container, `[data-codex-warmup-time="${prefix}"]`);
  const invalidTime = collected.found > 0 ? collected.invalid : false;
  const times = collected.found > 0 ? collected.values : [...base.times];
  const accCheckboxes = Array.from(container.querySelectorAll<HTMLInputElement>(`[data-codex-warmup-acc="${prefix}"]`));
  const accountIds =
    base.account_scope === "selected" && accCheckboxes.length > 0
      ? accCheckboxes.filter((c) => c.checked).map((c) => c.value).filter(Boolean)
      : [...base.account_ids];
  const relayInput = container.querySelector<HTMLInputElement>(`[data-codex-warmup-relay-threshold="${prefix}"]`);
  let relayThreshold = base.relay_threshold_percent ?? 50;
  let invalidThreshold = false;
  if (relayInput) {
    const rawStr = relayInput.value.trim();
    const parsed = rawStr === "" ? Number.NaN : Number(rawStr);
    if (Number.isInteger(parsed) && parsed >= 15 && parsed <= 85) {
      relayThreshold = parsed;
    } else {
      invalidThreshold = true;
    }
  }
  return {
    draft: {
      enabled: base.enabled,
      times: times.length ? [...times].sort().slice(0, 6) : ["08:00"],
      account_scope: base.account_scope,
      account_ids: Array.from(new Set(accountIds)),
      relay_enabled: base.relay_enabled === undefined ? true : Boolean(base.relay_enabled),
      relay_threshold_percent: relayThreshold,
    },
    invalidTime: invalidTime || times.length === 0,
    invalidThreshold,
  };
}

export function nextSuggestedWarmupSlot(existing: string[]): string {
  const used = new Set(existing);
  const last = existing[existing.length - 1] || "08:00";
  const m = last.match(WARMUP_TIME_RE);
  const baseMins = m ? Number(m[1]) * 60 + Number(m[2]) : 8 * 60;
  for (const offset of [300, 360, 240, 180, 120, 60, 30]) {
    const mins = (baseMins + offset) % (24 * 60);
    const cand = `${String(Math.floor(mins / 60)).padStart(2, "0")}:${String(mins % 60).padStart(2, "0")}`;
    if (!used.has(cand)) return cand;
  }
  return "13:00";
}

export interface CodexWarmupCardViewState {
  warmupDraft: DailyWarmupConfig | null;
  warmupDetailsOpen: boolean;
  warmupSaving: boolean;
  warmupRunning: boolean;
}

export function renderCodexWarmupCard(opts: {
  prefix: "sb" | "d";
  accounts: CodexAccountEntry[];
  warmupStatus: WarmupStatusPayload | null;
  busy: boolean;
  state: CodexWarmupCardViewState;
}): string {
  const { prefix, accounts, warmupStatus, busy, state } = opts;
  const savedWarmup = normalizeWarmupDraft(warmupStatus?.config);
  const warmupDraft = normalizeWarmupDraft(state.warmupDraft || savedWarmup);
  const dirty = isWarmupDraftDirty(warmupDraft, savedWarmup);
  const warmupSlots = warmupDraft.times.length ? warmupDraft.times : ["08:00"];
  const warmupBusy = Boolean(state.warmupSaving || state.warmupRunning || warmupStatus?.running || busy);
  const warmupRunning = Boolean(state.warmupRunning || warmupStatus?.running);
  const relayEnabled = warmupDraft.relay_enabled !== false;
  const relayThresholdVal = warmupDraft.relay_threshold_percent ?? 50;
  const multiAccount = accounts.filter((a) => a.enabled).length > 1;
  const osSync = warmupStatus?.os_sync;
  const codexExt = warmupStatus?.external_schedules || null;
  const codexExtRedundant = Boolean(codexExt?.warmup_redundant);

  const metaLines: string[] = [];
  if (!savedWarmup.enabled) {
    metaLines.push(`<div>${escapeHtml(t("codexWarmupOsDisabled"))}</div>`);
  } else if (osSync?.error) {
    metaLines.push(`<div>${escapeHtml(t("codexWarmupOsErr", { err: osSync.error }))}</div>`);
  } else if (osSync?.mode === "windows_schtasks") {
    metaLines.push(`<div>${escapeHtml(t("codexWarmupOsSynced", { n: osSync.tasks?.length ?? savedWarmup.times.length }))}</div>`);
  } else {
    metaLines.push(`<div>${escapeHtml(t("codexWarmupOsFallback"))}</div>`);
  }
  if (warmupStatus?.last_batch?.ran_at) {
    const lb = warmupStatus.last_batch;
    const age = formatRelativeAge(lb.ran_at) || "0s";
    metaLines.push(`<div>${escapeHtml(t("codexWarmupLastBatch", { slot: lb.slot, age, ok: lb.succeeded, total: lb.total }))}</div>`);
  }
  const lastRelay = warmupStatus?.last_relay;
  if (lastRelay && (lastRelay.updated_at || lastRelay.ran_at)) {
    const relayTs = Number(lastRelay.updated_at || lastRelay.ran_at);
    const age = formatRelativeAge(relayTs) || "0s";
    const targetName = lastRelay.target_label || lastRelay.target_account_id;
    const pct = lastRelay.active_5h_remaining_percent ?? savedWarmup.relay_threshold_percent ?? 50;
    if (lastRelay.status === "ok") {
      metaLines.push(`<div>${escapeHtml(t("codexWarmupLastRelayOk", { age, target: targetName, pct }))}</div>`);
    } else if (lastRelay.status === "skipped_active_5h") {
      metaLines.push(`<div>${escapeHtml(t("codexWarmupLastRelaySkippedActive", { age, target: targetName }))}</div>`);
    } else if (lastRelay.status === "skipped_weekly_exhausted") {
      metaLines.push(`<div>${escapeHtml(t("codexWarmupLastRelaySkippedWeekly", { age, target: targetName }))}</div>`);
    } else if (lastRelay.status === "error" || lastRelay.status === "probe_failed" || lastRelay.status === "rate_limited") {
      metaLines.push(`<div>${escapeHtml(t("codexWarmupLastRelayErr", { age, target: targetName, err: lastRelay.error || lastRelay.status }))}</div>`);
    }
  }

  const slotsHtml = warmupSlots
    .map(
      (slot, idx) => `<span class="warmup-slot-pill">
        ${renderWarmupTime24hControl(slot, "data-codex-warmup-time", prefix, idx, warmupBusy)}
        <button type="button" class="warmup-slot-del" data-codex-warmup-del-slot="${prefix}" data-slot-idx="${idx}" title="${escapeHtml(t("codexWarmupRemoveSlot"))}" ${warmupBusy || warmupSlots.length <= 1 ? "disabled" : ""}>×</button>
      </span>`,
    )
    .join("");

  const accCheckboxesHtml =
    warmupDraft.account_scope === "selected"
      ? `<div class="warmup-acc-list">${accounts
          .map((acc) => {
            const label = (acc.id === "default" && acc.email ? acc.email.split("@")[0] : acc.label) || acc.id;
            const checked = warmupDraft.account_ids.includes(acc.id);
            return `<label class="warmup-acc-chk">
              <input type="checkbox" data-codex-warmup-acc="${prefix}" value="${escapeHtml(acc.id)}" ${checked ? "checked" : ""} ${warmupBusy ? "disabled" : ""} />
              <span>${escapeHtml(label)}</span>
            </label>`;
          })
          .join("")}</div>`
      : "";

  const scopeHint =
    warmupDraft.account_scope === "active_only"
      ? t("codexWarmupScopeHintActiveOnly")
      : warmupDraft.account_scope === "all"
        ? t("codexWarmupScopeHintAll")
        : t("codexWarmupScopeHintSelected");

  const relayPresetsHtml = RELAY_PRESETS.map(
    (pct) => `<button type="button" class="warmup-preset-btn ${relayThresholdVal === pct ? "is-active" : ""}" data-codex-warmup-relay-preset="${prefix}" data-pct="${pct}" ${warmupBusy || !relayEnabled ? "disabled" : ""}>${pct}%</button>`,
  ).join("");

  const dirtyBarHtml = dirty
    ? `<div class="warmup-dirty-bar" role="status">
        <span class="warmup-dirty-text">${escapeHtml(t("codexWarmupUnsavedHint"))}</span>
        <div class="warmup-dirty-actions">
          <button type="button" class="btn btn-subtle warmup-dirty-btn" data-codex-warmup-discard="${prefix}" ${warmupBusy ? "disabled" : ""}>${escapeHtml(t("codexWarmupDiscard"))}</button>
          <button type="button" class="btn btn-primary warmup-dirty-btn" data-codex-warmup-save="${prefix}" ${warmupBusy ? "disabled" : ""}>${escapeHtml(t("codexWarmupSaveChanges"))}</button>
        </div>
      </div>`
    : "";

  const bodyHtml = state.warmupDetailsOpen
    ? `<div class="agy-adv-panel warmup-body">
        ${renderExternalSchedulesBanner(codexExt, "codex")}
        <div class="warmup-block ${warmupDraft.enabled ? "" : "is-muted"}">
          <div class="warmup-block-head">
            <div class="warmup-block-title-row">
              <span class="warmup-block-title">${escapeHtml(t("codexWarmupScheduleSectionTitle"))}</span>
              <span class="agy-pill ${warmupDraft.enabled ? "is-violet" : "is-warn"}">${escapeHtml(warmupDraft.enabled ? t("codexWarmupOn") : t("codexWarmupOff"))}</span>
            </div>
            <div class="warmup-block-actions">
              <button type="button" class="btn btn-subtle warmup-run-btn" data-codex-warmup-run="${prefix}" ${warmupBusy ? "disabled" : ""}>${escapeHtml(warmupRunning ? t("codexWarmupRunning") : t("codexWarmupRunNow"))}</button>
              <button type="button" class="agy-switch" role="switch" aria-checked="${warmupDraft.enabled}" aria-label="${escapeHtml(t("codexWarmupScheduleSectionTitle"))}" data-codex-warmup-toggle="${prefix}" ${warmupBusy ? "disabled" : ""}>
                <span class="agy-switch-thumb"></span>
              </button>
            </div>
          </div>
          <div class="warmup-label">${escapeHtml(t("codexWarmupTimesLabel"))}</div>
          <div class="warmup-slots">
            ${slotsHtml}
            ${warmupSlots.length < 6 ? `<button type="button" class="btn btn-subtle warmup-add-btn" data-codex-warmup-add-slot="${prefix}" ${warmupBusy ? "disabled" : ""}>${escapeHtml(t("codexWarmupAddSlot"))}</button>` : ""}
          </div>
          <div class="warmup-label">${escapeHtml(t("codexWarmupScopeLabel"))}</div>
          <div class="warmup-scope-row">
            <button type="button" class="warmup-scope-btn ${warmupDraft.account_scope === "active_only" ? "is-active" : ""}" data-codex-warmup-scope="${prefix}" data-scope="active_only" ${warmupBusy ? "disabled" : ""}>
              <span>${escapeHtml(t("codexWarmupScopeActiveOnly"))}</span>
              ${multiAccount && relayEnabled ? `<span class="warmup-scope-tag">${escapeHtml(t("codexWarmupTagStagger"))}</span>` : ""}
            </button>
            <button type="button" class="warmup-scope-btn ${warmupDraft.account_scope === "all" ? "is-active" : ""}" data-codex-warmup-scope="${prefix}" data-scope="all" ${warmupBusy ? "disabled" : ""}>
              <span>${escapeHtml(t("codexWarmupScopeAll"))}</span>
              ${multiAccount && relayEnabled ? `<span class="warmup-scope-tag">${escapeHtml(t("codexWarmupTagComplement"))}</span>` : ""}
            </button>
            <button type="button" class="warmup-scope-btn ${warmupDraft.account_scope === "selected" ? "is-active" : ""}" data-codex-warmup-scope="${prefix}" data-scope="selected" ${warmupBusy ? "disabled" : ""}>
              <span>${escapeHtml(t("codexWarmupScopeSelected"))}</span>
            </button>
          </div>
          ${accCheckboxesHtml}
          <div class="warmup-hint">${escapeHtml(scopeHint)}</div>
        </div>
        <div class="warmup-block ${relayEnabled ? "" : "is-muted"}">
          <div class="warmup-block-head">
            <div class="warmup-block-title-row">
              <span class="warmup-block-title">${escapeHtml(t("codexWarmupRelayLabel"))}</span>
              <span class="agy-pill ${relayEnabled ? "is-ok" : "is-warn"} mono tabular">${escapeHtml(relayEnabled ? t("codexWarmupRelayPill", { pct: relayThresholdVal }) : t("codexWarmupOff"))}</span>
            </div>
            <button type="button" class="agy-switch" role="switch" aria-checked="${relayEnabled}" aria-label="${escapeHtml(t("codexWarmupRelayLabel"))}" data-codex-warmup-relay-toggle="${prefix}" ${warmupBusy ? "disabled" : ""}>
              <span class="agy-switch-thumb"></span>
            </button>
          </div>
          <div class="warmup-hint">${escapeHtml(t("codexWarmupRelayDesc"))}</div>
          <div class="warmup-relay-controls">
            <div class="warmup-relay-presets-wrap">
              <span class="warmup-label">${escapeHtml(t("codexWarmupRelayThresholdLabel"))}</span>
              <div class="warmup-relay-presets">${relayPresetsHtml}</div>
            </div>
            <div class="agy-buffer-controls">
              <input type="number" class="agy-buffer-input" min="15" max="85" step="1" value="${escapeHtml(String(relayThresholdVal))}" data-codex-warmup-relay-threshold="${prefix}" aria-label="${escapeHtml(t("codexWarmupRelayThresholdLabel"))}" ${warmupBusy || !relayEnabled ? "disabled" : ""} />
              <span class="agy-buffer-unit">%</span>
            </div>
          </div>
        </div>
        ${dirtyBarHtml}
        ${metaLines.length ? `<div class="agy-auto-meta">${metaLines.join("")}</div>` : ""}
      </div>`
    : "";

  const summarySlots = savedWarmup.times.length <= 2
    ? savedWarmup.times.join(" · ")
    : `${savedWarmup.times[0]} +${savedWarmup.times.length - 1}`;
  const relayPillHtml =
    savedWarmup.relay_enabled !== false && accounts.length > 1
      ? `<span class="agy-pill is-ok mono tabular">${escapeHtml(t("codexWarmupRelayPill", { pct: savedWarmup.relay_threshold_percent ?? 50 }))}</span>`
      : "";
  const headerPillsHtml = savedWarmup.enabled
    ? `<span class="agy-pill is-violet mono tabular" title="${escapeHtml(savedWarmup.times.join(", "))}">${escapeHtml(summarySlots)}</span>${relayPillHtml}`
    : codexExtRedundant
      ? `<span class="agy-pill is-ok">${escapeHtml(t("warmupExtDetectedPill"))}</span>${relayPillHtml}`
      : `${relayPillHtml || `<span class="agy-pill is-warn">${escapeHtml(t("codexWarmupOff"))}</span>`}`;

  return `<section class="agy-auto-card">
    <div class="agy-auto-head">
      <div class="agy-auto-head-left">
        <span class="agy-auto-title">${ICONS.bell}<span>${escapeHtml(t("codexWarmupTitleShort"))}</span></span>
        ${headerPillsHtml}
      </div>
      <div class="agy-auto-head-right">
        <button type="button" class="agy-adv-btn ${state.warmupDetailsOpen ? "is-open" : ""}" data-codex-warmup-details="${prefix}" aria-expanded="${state.warmupDetailsOpen}">
          <span>${escapeHtml(state.warmupDetailsOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
          <span aria-hidden="true">${state.warmupDetailsOpen ? "▴" : "▾"}</span>
        </button>
      </div>
    </div>
    ${bodyHtml}
  </section>`;
}

export interface CodexWarmupControllerHost {
  app: App;
  prefix: "sb" | "d";
  getContainer: () => ParentNode;
  getPool: () => AccountPoolPayload | null;
  setPool: (pool: AccountPoolPayload) => void;
  getFallbackConfig: () => Partial<DailyWarmupConfig> | null | undefined;
  render: () => void;
  refreshQuotaAfterRun: () => Promise<void>;
  onAfterRun?: () => void;
}

export class CodexWarmupController {
  private readonly host: CodexWarmupControllerHost;
  private draft: DailyWarmupConfig | null = null;
  private saving = false;
  private running = false;
  private detailsOpen = false;

  constructor(host: CodexWarmupControllerHost) {
    this.host = host;
  }

  private savedConfig(): DailyWarmupConfig {
    return normalizeWarmupDraft(this.host.getPool()?.warmup?.config || this.host.getFallbackConfig());
  }

  getViewState(): CodexWarmupCardViewState {
    return {
      warmupDraft: this.draft || this.savedConfig(),
      warmupDetailsOpen: this.detailsOpen,
      warmupSaving: this.saving,
      warmupRunning: this.running,
    };
  }

  syncDraftFromDom(): void {
    if (!this.detailsOpen) return;
    const base = this.draft || this.savedConfig();
    const { draft } = collectWarmupDraftFromDom(this.host.getContainer(), this.host.prefix, base);
    this.draft = draft;
    this.host.render();
  }

  handleDomChange(target: HTMLElement): boolean {
    const p = this.host.prefix;
    if (
      target.closest(`[data-codex-warmup-time="${p}"]`) ||
      target.matches(`[data-codex-warmup-acc="${p}"]`) ||
      target.matches(`[data-codex-warmup-relay-threshold="${p}"]`)
    ) {
      this.syncDraftFromDom();
      return true;
    }
    return false;
  }

  private async persistConfig(
    nextCfg: DailyWarmupConfig,
    preservedDraft: DailyWarmupConfig | null,
    syncedKeys: ReadonlyArray<keyof DailyWarmupConfig>,
    toastMessage: string,
  ): Promise<void> {
    this.draft = preservedDraft || nextCfg;
    this.saving = true;
    this.host.render();
    try {
      const res = await this.host.app.callServerTool({
        name: MCP_TOOLS.CODEX_APP_WARMUP,
        arguments: { action: "configure", ...nextCfg },
      });
      const err = extractToolError(res);
      if (err) {
        showToast(err, true);
      } else {
        const payload = extractStructuredPayload<{ pool?: AccountPoolPayload; warmup?: { config?: DailyWarmupConfig } }>(res);
        if (payload?.pool) this.host.setPool(payload.pool);
        if (payload?.warmup?.config) {
          const synced = normalizeWarmupDraft(payload.warmup.config);
          if (preservedDraft) {
            const merged: DailyWarmupConfig = { ...preservedDraft };
            for (const key of syncedKeys) {
              (merged as unknown as Record<string, unknown>)[key] = synced[key];
            }
            this.draft = isWarmupDraftDirty(merged, synced) ? merged : synced;
          } else {
            this.draft = synced;
          }
        }
        showToast(toastMessage);
      }
    } catch (err) {
      showToast(extractToolError(null, err) || t("sbSaveFailed"), true);
    } finally {
      this.saving = false;
      this.host.render();
    }
  }

  async handleClick(button: HTMLButtonElement): Promise<boolean> {
    const p = this.host.prefix;
    const container = this.host.getContainer();
    const ds = button.dataset;

    if (ds.codexWarmupDetails === p) {
      if (this.detailsOpen) {
        const base = this.draft || this.savedConfig();
        this.draft = collectWarmupDraftFromDom(container, p, base).draft;
      }
      this.detailsOpen = !this.detailsOpen;
      this.host.render();
      return true;
    }

    if (ds.codexWarmupAddSlot === p) {
      const base = this.draft || this.savedConfig();
      const { draft } = collectWarmupDraftFromDom(container, p, base);
      if (draft.times.length < 6) {
        draft.times = [...draft.times, nextSuggestedWarmupSlot(draft.times)].sort();
        this.draft = draft;
        this.host.render();
      }
      return true;
    }

    if (ds.codexWarmupDelSlot === p) {
      const base = this.draft || this.savedConfig();
      const { draft } = collectWarmupDraftFromDom(container, p, base);
      const idx = Number(ds.slotIdx);
      if (draft.times.length > 1 && Number.isInteger(idx) && idx >= 0 && idx < draft.times.length) {
        draft.times = draft.times.filter((_, i) => i !== idx);
        this.draft = draft;
        this.host.render();
      }
      return true;
    }

    if (ds.codexWarmupDiscard === p) {
      this.draft = this.savedConfig();
      this.host.render();
      return true;
    }

    if (ds.codexWarmupToggle === p) {
      if (this.saving || this.running) return true;
      const saved = this.savedConfig();
      const base = this.draft || saved;
      const { draft, invalidTime } = collectWarmupDraftFromDom(container, p, base);
      const nextEnabled = !saved.enabled;
      const nextCfg: DailyWarmupConfig = { ...saved, enabled: nextEnabled };
      if (nextEnabled && nextCfg.account_scope === "selected" && nextCfg.account_ids.length === 0) {
        nextCfg.account_ids = (this.host.getPool()?.accounts || []).filter((a) => a.enabled).map((a) => a.id);
      }
      const preserved: DailyWarmupConfig = { ...(invalidTime ? base : draft), enabled: nextEnabled };
      await this.persistConfig(
        nextCfg,
        isWarmupDraftDirty(preserved, nextCfg) ? preserved : null,
        ["enabled"],
        nextEnabled ? t("codexWarmupSavedToast") : t("codexWarmupDisabledToast"),
      );
      return true;
    }

    if (ds.codexWarmupScope === p) {
      if (this.saving || this.running) return true;
      const saved = this.savedConfig();
      const base = this.draft || saved;
      const { draft, invalidTime } = collectWarmupDraftFromDom(container, p, base);
      const rawScope = ds.scope;
      const nextScope: DailyWarmupConfig["account_scope"] =
        rawScope === "selected" ? "selected" : rawScope === "active_only" ? "active_only" : "all";
      const nextIds =
        nextScope === "selected"
          ? (saved.account_ids.length > 0
              ? [...saved.account_ids]
              : (this.host.getPool()?.accounts || []).filter((a) => a.enabled).map((a) => a.id))
          : [...saved.account_ids];
      const nextCfg: DailyWarmupConfig = { ...saved, account_scope: nextScope, account_ids: nextIds };
      const preserved: DailyWarmupConfig = {
        ...(invalidTime ? base : draft),
        account_scope: nextScope,
        account_ids:
          nextScope === "selected" && (invalidTime ? base.account_ids : draft.account_ids).length === 0
            ? nextIds
            : (invalidTime ? base.account_ids : draft.account_ids),
      };
      const syncedKeys: Array<keyof DailyWarmupConfig> =
        nextScope === "selected" && saved.account_ids.length === 0
          ? ["account_scope", "account_ids"]
          : ["account_scope"];
      const toastMsg =
        nextScope === "active_only"
          ? t("codexWarmupScopeActiveOnlyToast")
          : nextScope === "all"
            ? t("codexWarmupScopeAllToast")
            : t("codexWarmupSavedToast");
      await this.persistConfig(
        nextCfg,
        isWarmupDraftDirty(preserved, nextCfg) ? preserved : null,
        syncedKeys,
        toastMsg,
      );
      return true;
    }

    if (ds.codexWarmupRelayToggle === p || ds.codexWarmupRelayPreset === p) {
      if (this.saving || this.running) return true;
      const saved = this.savedConfig();
      const base = this.draft || saved;
      const { draft, invalidTime } = collectWarmupDraftFromDom(container, p, base);
      const isToggle = ds.codexWarmupRelayToggle === p;
      let nextCfg: DailyWarmupConfig;
      let preserved: DailyWarmupConfig;
      let syncedKeys: Array<keyof DailyWarmupConfig>;
      if (isToggle) {
        const nextRelayEnabled = !(saved.relay_enabled !== false);
        nextCfg = { ...saved, relay_enabled: nextRelayEnabled };
        preserved = { ...(invalidTime ? base : draft), relay_enabled: nextRelayEnabled };
        syncedKeys = ["relay_enabled"];
      } else {
        const pct = Number(ds.pct);
        if (!Number.isInteger(pct) || pct < 15 || pct > 85) {
          showToast(t("codexWarmupRelayThresholdInvalid"), true);
          return true;
        }
        nextCfg = { ...saved, relay_threshold_percent: pct };
        preserved = { ...(invalidTime ? base : draft), relay_threshold_percent: pct };
        syncedKeys = ["relay_threshold_percent"];
      }
      await this.persistConfig(
        nextCfg,
        isWarmupDraftDirty(preserved, nextCfg) ? preserved : null,
        syncedKeys,
        t("codexWarmupRelaySavedToast"),
      );
      return true;
    }

    if (ds.codexWarmupSave === p) {
      if (this.saving || this.running) return true;
      const base = this.draft || this.savedConfig();
      const { draft, invalidTime, invalidThreshold } = collectWarmupDraftFromDom(container, p, base);
      if (invalidTime) {
        showToast(t("codexWarmupInvalidTime"), true);
        return true;
      }
      if (invalidThreshold) {
        showToast(t("codexWarmupRelayThresholdInvalid"), true);
        return true;
      }
      if (draft.account_scope === "selected" && draft.account_ids.length === 0) {
        showToast(t("codexWarmupSelectAccountErr"), true);
        return true;
      }
      await this.persistConfig(
        draft,
        null,
        ["enabled", "times", "account_scope", "account_ids", "relay_enabled", "relay_threshold_percent"],
        draft.enabled ? t("codexWarmupSavedToast") : t("codexWarmupRelaySavedToast"),
      );
      return true;
    }

    if (ds.codexWarmupRun === p) {
      if (this.running || this.saving) return true;
      const base = this.draft || this.savedConfig();
      const { draft } = collectWarmupDraftFromDom(container, p, base);
      if (draft.account_scope === "selected" && draft.account_ids.length === 0) {
        showToast(t("codexWarmupSelectAccountErr"), true);
        return true;
      }
      const targetIds = draft.account_scope === "selected" ? draft.account_ids : undefined;
      const runArgs: Record<string, unknown> = { action: "run_now", account_scope: draft.account_scope };
      if (targetIds) runArgs.account_ids = targetIds;
      this.running = true;
      this.host.render();
      try {
        const res = await this.host.app.callServerTool({
          name: MCP_TOOLS.CODEX_APP_WARMUP,
          arguments: runArgs,
        });
        const err = extractToolError(res);
        if (err) {
          showToast(err, true);
        } else {
          const payload = extractStructuredPayload<{ pool?: AccountPoolPayload; batch?: { succeeded?: number; total?: number } }>(res);
          if (payload?.pool) this.host.setPool(payload.pool);
          await this.host.refreshQuotaAfterRun();
          showToast(t("codexWarmupRunDoneToast", { ok: payload?.batch?.succeeded ?? 0, total: payload?.batch?.total ?? 0 }));
        }
      } catch (err) {
        showToast(extractToolError(null, err) || t("refreshFailed"), true);
      } finally {
        this.running = false;
        this.host.onAfterRun?.();
        this.host.render();
      }
      return true;
    }

    return false;
  }
}
