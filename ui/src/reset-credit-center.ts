/**
 * Shared Reset Credit Center & Task Continuity UI renderer for Sidebar and Dashboard.
 *
 * Single Source of Truth separating:
 *  - Global unified reset intelligence (Tibo monitor) & unified auto-use policy (applies to ALL accounts, never hidden when active account is unavailable/API key)
 *  - Per-account reset credit assets & direct isolated redemption (without switching global default account)
 *  - Cross-account task continuity status card
 */

import { t } from "./i18n.js";
import { ICONS } from "./icons.js";
import { MCP_TOOLS } from "./tool-names.js";
import {
  clampQuotaRaw,
  defaultConditionForMetric,
  escapeHtml,
  extractStructuredPayload,
  extractToolError,
  formatCompactMonthDayTime,
  formatQuotaPct,
  formatRelativeAge,
  formatResetCreditExpiry,
  loadScopedPendingRedeemKey,
  renderResetScenarioBuilder,
  renderTiboInsightsCard,
  renderTiboLastResetBadge,
  renderTiboSaysBadge,
  resolveQuotaTone,
  saveScopedPendingRedeemKey,
  showToast,
  sortResetConditionsByPriority,
  sortResetScenariosByPriority,
  syncResetScenariosFromDom,
  triggerButtonSpin,
  type AccountPoolPayload,
  type CodexAccountEntry,
  type ConsumeResetCreditPayload,
  type QuotaPayload,
  type ResetCreditItem,
  type ResetCreditMetric,
  type ResetCreditPolicy,
  type TaskContinuityPayload,
  type TiboMonitorPayload,
  type UserPrefsPayload,
} from "./shared.js";

export const RESET_CREDIT_CENTER_CSS = `
.rc-root {
  display: grid;
  gap: 10px;
  min-width: 0;
}
.rc-root > * { min-width: 0; }
.rc-session-select {
  max-width: 176px;
  height: 24px;
  font-size: 11.5px;
  text-overflow: ellipsis;
  overflow: hidden;
  white-space: nowrap;
}
.rc-session-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 4px;
  flex-wrap: wrap;
}
.rc-mini-btn {
  height: 24px;
  padding: 0 8px;
  font-size: 11px;
  flex: none;
}
.rc-kpi-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}
.rc-kpi {
  padding: 7px 9px;
  border-radius: var(--fg-radius-sm, 10px);
  border: 1px solid var(--fg-border);
  background: var(--fg-surface-soft);
  display: grid;
  gap: 2px;
  min-width: 0;
}
.rc-kpi-label {
  font-size: 11px;
  color: var(--fg-subtle);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rc-kpi-val {
  font-size: 15px;
  font-weight: 700;
  color: var(--fg-text);
}
.rc-kpi-val.is-warn { color: var(--fg-warn); }
.rc-kpi-val.is-err { color: var(--fg-err); }
.rc-kpi-val.is-ok { color: var(--fg-ok); }
.rc-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.rc-section-left {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  min-width: 0;
}
.rc-section-title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--fg-text);
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.rc-acc-list {
  display: grid;
  gap: 8px;
}
.rc-root.is-wide .rc-acc-list {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
@media (max-width: 720px) {
  .rc-root.is-wide .rc-acc-list {
    grid-template-columns: minmax(0, 1fr);
  }
}
.rc-acc-card {
  padding: 10px 11px;
  border-radius: var(--fg-radius-sm, 10px);
  border: 1px solid var(--fg-border);
  background: var(--fg-surface);
  display: grid;
  gap: 7px;
  min-width: 0;
}
.rc-acc-card.is-active {
  border-color: color-mix(in srgb, var(--fg-ok) 40%, var(--fg-border));
}
.rc-acc-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
.rc-acc-ident {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.rc-acc-name-row {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  min-width: 0;
}
.rc-acc-name {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--fg-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 210px;
}
.rc-acc-email {
  font-size: 11px;
  color: var(--fg-subtle);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rc-acc-metrics {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.rc-acc-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-wrap: wrap;
  padding-top: 4px;
  border-top: 1px solid var(--fg-border);
}
.rc-acc-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.rc-confirm-inline {
  padding: 8px 9px;
  border-radius: 8px;
  border: 1px solid color-mix(in srgb, var(--fg-err) 38%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 8%, var(--fg-surface));
  display: grid;
  gap: 6px;
  font-size: 11.5px;
  color: var(--fg-text);
}
.rc-confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}
.rc-pending-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.rc-inline-field {
  display: grid;
  gap: 4px;
}
.rc-inline-field label {
  font-size: 11px;
  color: var(--fg-muted);
}
.rc-history-list {
  display: grid;
  gap: 4px;
  margin-top: 4px;
}
.rc-history-row {
  font-size: 11.5px;
  color: var(--fg-muted);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 6px;
  border-radius: 6px;
  background: var(--fg-surface-soft);
}
.rc-jump-card {
  padding: 10px 12px;
  border-radius: var(--fg-radius-sm, 10px);
  border: 1px solid var(--fg-border);
  background: var(--fg-surface-soft);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.rc-jump-text {
  display: grid;
  gap: 2px;
  min-width: 0;
  flex: 1 1 200px;
}
.rc-jump-title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--fg-text);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.rc-jump-desc {
  font-size: 11.5px;
  color: var(--fg-muted);
}
.rc-policy-foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  flex-wrap: wrap;
  padding-top: 6px;
}
.cont-banner {
  padding: 9px 11px;
  border-radius: var(--fg-radius-sm, 10px);
  border: 1px solid color-mix(in srgb, var(--fg-accent) 34%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 7%, var(--fg-surface));
  display: grid;
  gap: 6px;
  min-width: 0;
}
.cont-banner.is-warn {
  border-color: color-mix(in srgb, var(--fg-warn) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 8%, var(--fg-surface));
}
.cont-banner.is-ok {
  border-color: color-mix(in srgb, var(--fg-ok) 40%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 7%, var(--fg-surface));
}
.cont-banner.is-err {
  border-color: color-mix(in srgb, var(--fg-err) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 8%, var(--fg-surface));
}
.cont-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-wrap: wrap;
}
.cont-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--fg-text);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.cont-meta {
  font-size: 11.5px;
  color: var(--fg-muted);
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.cont-summary {
  margin: 0;
  padding: 7px 8px;
  border-radius: 7px;
  border: 1px solid var(--fg-border);
  background: var(--fg-surface-soft);
  font-size: 11.5px;
  color: var(--fg-text);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 140px;
  overflow: auto;
}
`;

export interface ResetCreditCenterRenderOptions {
  scope: "sb" | "d";
  pool: AccountPoolPayload | null;
  activeQuota: QuotaPayload | null;
  effectiveAccountId?: string | null;
  tiboData: TiboMonitorPayload | null;
  tiboEnabled: boolean;
  tiboChecking: boolean;
  tiboDetailsOpen: boolean;
  policyDraft: ResetCreditPolicy;
  policyDirty: boolean;
  policyDetailsOpen: boolean;
  policySaveDisabled?: boolean;
  historyOpen?: boolean;
  busyAccountId?: string | null;
  refreshingAll?: boolean;
  redeemingAccountId?: string | null;
  confirmAccountId?: string | null;
  selectedCreditByAccount?: Record<string, string>;
  redeemErrorByAccount?: Record<string, string>;
}

function accountDisplayLabel(acc: CodexAccountEntry): string {
  const email = (acc.email || "").trim();
  if (email && acc.id === "default") return email.split("@")[0] || email;
  return acc.label || email || acc.id;
}

function accountEffectiveCredits(
  acc: CodexAccountEntry,
  activeQuota: QuotaPayload | null,
): {
  count: number | null;
  cards: ResetCreditItem[];
  status: string;
  eligibleHint: boolean | null;
  checkedAt: number | null;
} {
  const liveMatches =
    activeQuota?.available &&
    typeof activeQuota.account_id === "string" &&
    activeQuota.account_id === acc.id &&
    (typeof acc.credits_checked_at !== "number" ||
      (typeof activeQuota.fetched_at === "number" && activeQuota.fetched_at >= acc.credits_checked_at));

  if (liveMatches && activeQuota) {
    const cards = Array.isArray(activeQuota.reset_credits) ? activeQuota.reset_credits : [];
    const count =
      typeof activeQuota.reset_credits_available === "number"
        ? activeQuota.reset_credits_available
        : cards.filter((c) => c.status === "available" || c.status === "unknown").length;
    return {
      count,
      cards,
      status: "fresh",
      eligibleHint: typeof activeQuota.reset_eligible_hint === "boolean" ? activeQuota.reset_eligible_hint : null,
      checkedAt: typeof activeQuota.fetched_at === "number" ? activeQuota.fetched_at : acc.credits_checked_at ?? null,
    };
  }

  const cards = Array.isArray(acc.reset_credits) ? acc.reset_credits : [];
  const count = typeof acc.reset_credits_available === "number" ? acc.reset_credits_available : null;
  const fallbackStatus = !acc.enabled || !acc.has_auth ? "unavailable" : count === null ? "unknown" : "cached";
  return {
    count,
    cards,
    status: acc.credits_status || fallbackStatus,
    eligibleHint: typeof acc.reset_eligible_hint === "boolean" ? acc.reset_eligible_hint : null,
    checkedAt: acc.credits_checked_at ?? acc.last_checked_at ?? null,
  };
}

function countExpiringSoon(cards: ResetCreditItem[], nowSec: number): number {
  const cutoff = nowSec + 7 * 86400;
  let total = 0;
  for (const c of cards) {
    if (c.status !== "available" && c.status !== "unknown") continue;
    if (typeof c.expires_at === "number" && Number.isFinite(c.expires_at) && c.expires_at > nowSec && c.expires_at <= cutoff) {
      total += 1;
    }
  }
  return total;
}

export function renderResetCreditCenter(opts: ResetCreditCenterRenderOptions): string {
  const { scope, pool, activeQuota, tiboData, tiboEnabled, policyDraft, policyDirty } = opts;
  const isWide = scope === "d";
  const accounts = pool?.accounts || [];
  const nowSec = Date.now() / 1000;

  let totalCards = 0;
  let expiringSoon = 0;
  const accountViews = accounts.map((acc) => {
    const info = accountEffectiveCredits(acc, activeQuota);
    if (typeof info.count === "number" && info.count > 0) totalCards += info.count;
    expiringSoon += countExpiringSoon(info.cards, nowSec);
    return { acc, info };
  });

  // Section 1: Global Unified Reset Intelligence (Tibo) — ALWAYS visible regardless of single-account state
  const tiboStatusLine = !tiboEnabled
    ? ""
    : tiboData?.checked_at
      ? `${t("tiboLastChecked", { time: formatRelativeAge(tiboData.checked_at) || "0s" })} · ${
          tiboData.active_plan?.scheduled_at && tiboData.active_plan.scheduled_at > nowSec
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

  const tiboCardHtml = `<section class="agy-auto-card" data-rc-section="tibo">
    <div class="agy-auto-head">
      <div class="agy-auto-head-left">
        <span class="agy-auto-title">${ICONS.bell}<span>${escapeHtml(t("rcGlobalIntelTitle"))}</span></span>
        <span class="agy-pill is-info">${escapeHtml(t("rcGlobalIntelScopeChip"))}</span>
        ${tiboEnabled ? `${renderTiboSaysBadge(tiboData)}${renderTiboLastResetBadge(tiboData)}` : `<span class="agy-pill">${escapeHtml(t("codexWarmupOff"))}</span>`}
      </div>
      <div class="agy-auto-head-right">
        <button type="button" class="agy-adv-btn ${opts.tiboDetailsOpen ? "is-open" : ""}" data-rc-tibo-details="${scope}" aria-expanded="${opts.tiboDetailsOpen}">
          <span>${escapeHtml(opts.tiboDetailsOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
          <span aria-hidden="true">${opts.tiboDetailsOpen ? "▴" : "▾"}</span>
        </button>
        <button type="button" class="agy-switch" role="switch" aria-checked="${tiboEnabled}" aria-label="${escapeHtml(t("tiboMonitorEnable"))}" data-rc-tibo-toggle="${scope}">
          <span class="agy-switch-thumb"></span>
        </button>
      </div>
    </div>
    ${
      opts.tiboDetailsOpen
        ? `<div class="agy-adv-panel">
            <div class="agy-toggle-desc">${escapeHtml(t("tiboMonitorEnable"))}</div>
            ${
              tiboEnabled
                ? `${renderTiboInsightsCard(tiboData)}
                  ${tiboStatusLine ? `<div class="agy-toggle-desc">${escapeHtml(tiboStatusLine)}</div>` : ""}
                  <div class="rc-acc-actions">
                    <button type="button" class="btn btn-subtle rc-mini-btn" data-rc-tibo-check="${scope}" ${opts.tiboChecking ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("tiboCheckNow"))}</span></button>
                    <button type="button" class="btn btn-subtle rc-mini-btn" data-open-url="https://x.com/thsottiaux">${ICONS.externalLink}<span>${escapeHtml(t("tiboVisitProfile"))}</span></button>
                  </div>`
                : ""
            }
          </div>`
        : ""
    }
  </section>`;

  // Section 2: Per-Account Reset Credit Assets
  const kpiStripHtml = `<div class="rc-kpi-strip">
    <div class="rc-kpi">
      <span class="rc-kpi-label">${escapeHtml(t("rcSummaryAccounts"))}</span>
      <span class="rc-kpi-val mono tabular">${accounts.length}</span>
    </div>
    <div class="rc-kpi">
      <span class="rc-kpi-label">${escapeHtml(t("rcSummaryAvailCards"))}</span>
      <span class="rc-kpi-val ${totalCards > 0 ? "is-warn" : ""} mono tabular">${totalCards}</span>
    </div>
    <div class="rc-kpi">
      <span class="rc-kpi-label">${escapeHtml(t("rcSummaryExpiring"))}</span>
      <span class="rc-kpi-val ${expiringSoon > 0 ? "is-err" : ""} mono tabular">${expiringSoon}</span>
    </div>
  </div>`;

  const accountCardsHtml = accountViews.length
    ? `<div class="rc-acc-list">${accountViews
        .map(({ acc, info }) => {
          const title = accountDisplayLabel(acc);
          const subEmail = acc.email || acc.id;
          const isEffective = Boolean(opts.effectiveAccountId && opts.effectiveAccountId === acc.id);
          const availCards = info.cards.filter((c) => c.status === "available" || c.status === "unknown");
          const expiry = formatResetCreditExpiry(availCards);
          const pendingKey = loadScopedPendingRedeemKey(acc.id);
          const isBusy = Boolean(opts.refreshingAll || opts.busyAccountId === acc.id || opts.redeemingAccountId === acc.id);
          const isRedeeming = opts.redeemingAccountId === acc.id;
          const isConfirmOpen = opts.confirmAccountId === acc.id;
          const selectedCardId = opts.selectedCreditByAccount?.[acc.id] || "";
          const redeemErr = opts.redeemErrorByAccount?.[acc.id] || "";

          const pRem = clampQuotaRaw(acc.effective_primary_remaining ?? acc.primary_remaining_percent);
          const sRem = clampQuotaRaw(acc.effective_secondary_remaining ?? acc.secondary_remaining_percent);
          const pTone = pRem === null ? "" : resolveQuotaTone(pRem).cls;
          const sTone = sRem === null ? "" : resolveQuotaTone(sRem).cls;

          const creditPill =
            info.status === "unavailable"
              ? `<span class="agy-pill is-err">${escapeHtml(t("rcStatusUnavailable"))}</span>`
              : info.count === null || info.status === "unknown"
                ? `<span class="agy-pill is-info">${escapeHtml(t("rcStatusUnknown"))}</span>`
                : `<span class="agy-pill ${info.count > 0 ? "is-warn" : ""} mono tabular">${escapeHtml(t("quotaCredits", { n: info.count }))}</span>`;

          const cardSelectHtml =
            availCards.length >= 2
              ? `<div class="rc-inline-field">
                  <label>${escapeHtml(t("sbCreditSelectCard"))}</label>
                  <select class="rc-select" data-rc-card-select="${scope}" data-acc-id="${escapeHtml(acc.id)}" ${isBusy ? "disabled" : ""}>
                    <option value="" ${!selectedCardId ? "selected" : ""}>${escapeHtml(t("sbCreditAutoSelect"))}</option>
                    ${availCards
                      .map((c, idx) => {
                        const base = c.title || `${c.reset_type} #${idx + 1} (${c.id.slice(0, 8)})`;
                        const exp =
                          typeof c.expires_at === "number" && Number.isFinite(c.expires_at) && c.expires_at > 0
                            ? ` · ${t("quotaCreditExpiresShort", { at: formatCompactMonthDayTime(c.expires_at) })}`
                            : "";
                        return `<option value="${escapeHtml(c.id)}" ${selectedCardId === c.id ? "selected" : ""}>${escapeHtml(base + exp)}</option>`;
                      })
                      .join("")}
                  </select>
                </div>`
              : "";

          const canRedeem = Boolean(acc.enabled && acc.has_auth && ((info.count ?? 0) > 0 || pendingKey));
          const syncAge = info.checkedAt ? formatRelativeAge(info.checkedAt) || "0s" : "";

          return `<article class="rc-acc-card ${acc.is_active ? "is-active" : ""}" data-rc-account="${escapeHtml(acc.id)}">
            <div class="rc-acc-top">
              <div class="rc-acc-ident">
                <div class="rc-acc-name-row">
                  <span class="rc-acc-name" title="${escapeHtml(title)}">${escapeHtml(title)}</span>
                  ${acc.is_active ? `<span class="agy-pill is-ok">${escapeHtml(t("accGlobalActiveBadge"))}</span>` : ""}
                  ${isEffective && !acc.is_active ? `<span class="agy-pill is-accent">${escapeHtml(t("accSessionPinnedChip"))}</span>` : ""}
                  ${acc.plan_type ? `<span class="agy-pill is-accent">${escapeHtml(String(acc.plan_type).toUpperCase())}</span>` : ""}
                </div>
                <span class="rc-acc-email" title="${escapeHtml(subEmail)}">${escapeHtml(subEmail)}</span>
              </div>
              ${creditPill}
            </div>
            <div class="rc-acc-metrics">
              <span class="agy-pill ${pTone} mono tabular">5H ${pRem === null ? "—" : `${formatQuotaPct(pRem)}%`}</span>
              <span class="agy-pill ${sTone} mono tabular">7D ${sRem === null ? "—" : `${formatQuotaPct(sRem)}%`}</span>
              ${expiry ? `<span class="agy-pill ${expiry.sbTone === "is-err" ? "is-err" : expiry.sbTone === "is-warn" ? "is-warn" : ""} mono tabular" title="${escapeHtml(expiry.fullTitle)}">${escapeHtml(expiry.label)}</span>` : ""}
            </div>
            ${cardSelectHtml}
            ${info.eligibleHint === false && (info.count ?? 0) > 0 ? `<div class="credit-hint-box">${escapeHtml(t("sbCreditNotExhaustedHint"))}</div>` : ""}
            ${
              pendingKey && !isRedeeming
                ? `<div class="credit-hint-box rc-pending-row">
                    <span>${escapeHtml(t("sbCreditRetryPendingHint"))}</span>
                    <button type="button" class="btn btn-subtle rc-mini-btn" data-rc-clear-pending="${scope}" data-acc-id="${escapeHtml(acc.id)}">${escapeHtml(t("sbCreditClearPending"))}</button>
                  </div>`
                : ""
            }
            ${redeemErr ? `<div class="credit-error-box">${escapeHtml(redeemErr)}</div>` : ""}
            ${
              isConfirmOpen
                ? `<div class="rc-confirm-inline">
                    <span>${escapeHtml(t("sbUseResetConfirm", { label: `${title} (${subEmail})` }))}</span>
                    <div class="rc-confirm-actions">
                      <button type="button" class="btn btn-danger rc-mini-btn" data-rc-confirm-redeem="${scope}" data-acc-id="${escapeHtml(acc.id)}" ${isRedeeming ? "disabled" : ""}>${escapeHtml(t("sbConfirmYes"))}</button>
                      <button type="button" class="btn btn-subtle rc-mini-btn" data-rc-cancel-redeem="${scope}" data-acc-id="${escapeHtml(acc.id)}">${escapeHtml(t("sbConfirmNo"))}</button>
                    </div>
                  </div>`
                : ""
            }
            <div class="rc-acc-foot">
              <span class="agy-updated">${escapeHtml(syncAge ? t("accPassiveHint", { time: syncAge }) : t("accNeverSynced"))}</span>
              <div class="rc-acc-actions">
                <button type="button" class="btn btn-subtle rc-mini-btn" data-rc-refresh-acc="${scope}" data-acc-id="${escapeHtml(acc.id)}" ${isBusy || !acc.has_auth ? "disabled" : ""}>${escapeHtml(t("agyRefreshOne"))}</button>
                <button type="button" class="btn ${canRedeem ? "btn-primary" : "btn-subtle"} rc-mini-btn" data-rc-open-redeem="${scope}" data-acc-id="${escapeHtml(acc.id)}" ${!canRedeem || isBusy ? "disabled" : ""}>${escapeHtml(isRedeeming ? t("sbUsingCredit") : t("rcRedeemForAccountBtn"))}</button>
              </div>
            </div>
          </article>`;
        })
        .join("")}</div>`
    : `<div class="agy-unavail-box"><span class="muted">${escapeHtml(t("rcNoCardsHint"))}</span></div>`;

  const accountsSectionHtml = `<section class="agy-auto-card" data-rc-section="accounts">
    <div class="rc-section-head">
      <div class="rc-section-left">
        <span class="rc-section-title">${ICONS.gauge}<span>${escapeHtml(t("rcAccountsTitle"))}</span></span>
        <span class="agy-pill is-accent">${escapeHtml(t("rcAccountsScopeChip"))}</span>
      </div>
      <button type="button" class="btn btn-subtle rc-mini-btn" data-rc-refresh-all="${scope}" ${opts.refreshingAll ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("agyRefreshAll"))}</span></button>
    </div>
    <div class="agy-toggle-desc">${escapeHtml(t("rcAccountsDesc"))}</div>
    ${kpiStripHtml}
    ${accountCardsHtml}
  </section>`;

  // Section 3: Unified Auto-Use Policy (Applies to All Accounts)
  const policyCardHtml = `<section class="agy-auto-card ${policyDirty ? "is-dirty" : ""}" data-rc-section="policy">
    <div class="agy-auto-head">
      <div class="agy-auto-head-left">
        <span class="agy-auto-title">${escapeHtml(t("rcUnifiedPolicyTitle"))}</span>
        <span class="agy-pill is-info">${escapeHtml(t("rcUnifiedPolicyScopeChip"))}</span>
        <span class="agy-pill ${policyDraft.allow_model_auto_use ? "is-ok" : ""}">${escapeHtml(policyDraft.allow_model_auto_use ? t("codexWarmupOn") : t("codexWarmupOff"))}</span>
        ${policyDirty ? `<span class="sb-pending-tag">${escapeHtml(t("orchPendingTag"))}</span>` : ""}
      </div>
      <div class="agy-auto-head-right">
        <button type="button" class="agy-adv-btn ${opts.policyDetailsOpen ? "is-open" : ""}" data-rc-policy-details="${scope}" aria-expanded="${opts.policyDetailsOpen}">
          <span>${escapeHtml(opts.policyDetailsOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
          <span aria-hidden="true">${opts.policyDetailsOpen ? "▴" : "▾"}</span>
        </button>
        <button type="button" class="agy-switch" role="switch" aria-checked="${policyDraft.allow_model_auto_use}" aria-label="${escapeHtml(t("sbAutoCreditEnable"))}" data-rc-auto-policy-toggle="${scope}">
          <span class="agy-switch-thumb"></span>
        </button>
      </div>
    </div>
    ${
      opts.policyDetailsOpen
        ? `<div class="agy-adv-panel">
            <div class="agy-toggle-desc">${escapeHtml(t("sbAutoCreditEnable"))}</div>
            ${
              policyDraft.allow_model_auto_use
                ? `<div class="sb-field sb-field-inline">
                    <label for="${scope}-cond-reserve">${escapeHtml(t("sbCondReserve"))}</label>
                    <input id="${scope}-cond-reserve" class="sb-input mono tabular" type="number" min="0" max="20" step="1" value="${policyDraft.min_reset_credits_reserve}" />
                  </div>
                  <div class="agy-toggle-desc">${escapeHtml(t("sbAutoCreditOrHint"))}</div>
                  ${renderResetScenarioBuilder(policyDraft.scenarios, scope)}
                  <div class="rc-policy-foot">
                    ${policyDirty ? `<button type="button" class="btn btn-subtle rc-mini-btn" data-rc-policy-discard="${scope}">${escapeHtml(t("orchDiscardBtn"))}</button>` : ""}
                    <button type="button" class="btn btn-primary rc-mini-btn" data-rc-policy-save="${scope}" ${opts.policySaveDisabled ? "disabled" : ""}>${escapeHtml(t("sbSavePolicy"))}</button>
                  </div>`
                : ""
            }
          </div>`
        : ""
    }
  </section>`;

  // Section 4: Recent Redemption History across all accounts
  const history = pool?.reset_credit_history || [];
  const historyCardHtml =
    history.length > 0 || opts.historyOpen
      ? `<section class="agy-auto-card" data-rc-section="history">
          <div class="agy-auto-head">
            <div class="agy-auto-head-left">
              <span class="agy-auto-title">${ICONS.history}<span>${escapeHtml(t("rcHistoryTitle"))}</span></span>
              <span class="agy-pill mono tabular">${history.length}</span>
            </div>
            <div class="agy-auto-head-right">
              <button type="button" class="agy-adv-btn ${opts.historyOpen ? "is-open" : ""}" data-rc-history-toggle="${scope}" aria-expanded="${Boolean(opts.historyOpen)}">
                <span>${escapeHtml(opts.historyOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
                <span aria-hidden="true">${opts.historyOpen ? "▴" : "▾"}</span>
              </button>
            </div>
          </div>
          ${
            opts.historyOpen
              ? history.length
                ? `<div class="rc-history-list">${history
                    .slice(0, 12)
                    .map((item) => {
                      const age = formatRelativeAge(item.at) || "0s";
                      const okCls = item.outcome === "reset" || item.outcome === "alreadyRedeemed" ? "is-ok" : "is-warn";
                      return `<div class="rc-history-row">
                        <span>${escapeHtml(item.account_label || item.account_id)}</span>
                        <span class="agy-pill ${okCls} mono tabular">${escapeHtml(item.outcome)} · ${escapeHtml(age)}</span>
                      </div>`;
                    })
                    .join("")}</div>`
                : `<div class="agy-toggle-desc">${escapeHtml(t("rcHistoryEmpty"))}</div>`
              : ""
          }
        </section>`
      : "";

  return `<div class="rc-root ${isWide ? "is-wide" : ""}" data-rc-center="${scope}">
    ${tiboCardHtml}
    ${policyCardHtml}
    ${accountsSectionHtml}
    ${historyCardHtml}
  </div>`;
}

export function renderOrchestrationResetJumpCard(
  pool: AccountPoolPayload | null,
  tiboData: TiboMonitorPayload | null,
  tiboEnabled: boolean,
): string {
  const accounts = pool?.accounts || [];
  let totalCards = 0;
  for (const acc of accounts) {
    if (typeof acc.reset_credits_available === "number" && acc.reset_credits_available > 0) {
      totalCards += acc.reset_credits_available;
    }
  }
  return `<div class="rc-jump-card" data-rc-orch-jump>
    <div class="rc-jump-text">
      <span class="rc-jump-title">
        <span>${escapeHtml(t("rcOrchJumpTitle"))}</span>
        <span class="agy-pill ${totalCards > 0 ? "is-warn" : ""} mono tabular">${escapeHtml(t("quotaCredits", { n: totalCards }))}</span>
        ${tiboEnabled ? renderTiboSaysBadge(tiboData) : ""}
      </span>
      <span class="rc-jump-desc">${escapeHtml(t("rcOrchJumpDesc"))}</span>
    </div>
    <button type="button" class="btn btn-subtle" data-open-reset-center="d">${escapeHtml(t("rcOrchJumpBtn"))}</button>
  </div>`;
}

export function renderContinuityBanner(
  continuity: TaskContinuityPayload | null | undefined,
  opts: { expanded?: boolean; toggleId?: string; accountLabelMap?: Record<string, string> } = {},
): string {
  if (!continuity) return "";
  const state = continuity.state || "running";
  const isErr = state === "failed";
  const isCancelled = state === "cancelled";
  const isWarn = state === "needs_confirmation" || state === "waiting_reset" || state === "waiting_route";
  const isOk = state === "completed";
  const stateLabel =
    state === "resuming" || state === "checkpointing" || state === "reconciling"
      ? t("contStateResuming")
      : state === "needs_confirmation"
        ? t("contStateNeedsConfirm")
        : state === "waiting_reset" || state === "waiting_route"
          ? t("contStateWaiting")
          : state === "completed"
            ? t("contStateCompleted")
            : state === "failed"
              ? t("contStateFailed")
              : state === "cancelled"
                ? t("contStateCancelled")
                : t("contStateRunning");

  const labelOf = (id?: string | null): string => {
    if (!id) return "—";
    return opts.accountLabelMap?.[id] || id;
  };
  const modeLabel =
    continuity.handoff_mode === "cross_account_handoff"
      ? t("contModeHandoff")
      : continuity.handoff_mode === "native_thread"
        ? t("contModeNative")
        : t("contModeCheckpoint");

  const conflicts = Array.isArray(continuity.external_conflicts) ? continuity.external_conflicts : [];
  const uncertain = Array.isArray(continuity.uncertain_commands) ? continuity.uncertain_commands : [];
  const uncertainLabels = uncertain
    .map((item) => (typeof item === "string" ? item : String((item as Record<string, unknown>)?.command || "")))
    .filter(Boolean)
    .slice(0, 3);
  const summaryText = (continuity.handoff_summary || "").trim();
  const toggleAttr = opts.toggleId ? `data-cont-toggle="${escapeHtml(opts.toggleId)}"` : "";
  const toneCls = isErr ? "is-err" : isWarn ? "is-warn" : isOk ? "is-ok" : "";
  const pillCls = isErr ? "is-err" : isWarn ? "is-warn" : isOk ? "is-ok" : isCancelled ? "" : "is-accent";

  return `<div class="cont-banner ${toneCls}" role="status" data-continuity-task="${escapeHtml(continuity.logical_task_id)}">
    <div class="cont-head">
      <span class="cont-title">
        ${ICONS.bolt}
        <span>${escapeHtml(t("contTitle"))}</span>
        <span class="agy-pill ${pillCls}">${escapeHtml(stateLabel)}</span>
        <span class="agy-pill mono tabular">${escapeHtml(t("contAttemptBadge", { attempt: continuity.attempt, max: continuity.max_attempts }))}</span>
      </span>
      ${
        summaryText && opts.toggleId
          ? `<button type="button" class="btn btn-subtle rc-mini-btn" ${toggleAttr}>${escapeHtml(opts.expanded ? t("contHideHandoff") : t("contViewHandoff"))}</button>`
          : ""
      }
    </div>
    <div class="cont-meta">
      ${
        continuity.from_account_id && continuity.to_account_id
          ? `<span class="mono">${escapeHtml(t("contSwitchLine", { from: labelOf(continuity.from_account_id), to: labelOf(continuity.to_account_id) }))}</span>`
          : ""
      }
      <span class="agy-pill is-info">${escapeHtml(modeLabel)}</span>
    </div>
    ${
      conflicts.length > 0
        ? `<div class="agy-toggle-desc">${escapeHtml(t("contConflictHint", { files: conflicts.join(", ") }))}</div>`
        : ""
    }
    ${
      uncertain.length > 0
        ? `<div class="agy-toggle-desc">${escapeHtml(t("contUncertainHint", { count: uncertain.length, commands: uncertainLabels.join(", ") || "shell" }))}</div>`
        : ""
    }
    ${opts.expanded && summaryText ? `<pre class="cont-summary">${escapeHtml(summaryText)}</pre>` : ""}
  </div>`;
}

export interface ResetCreditCenterHost {
  scope: "sb" | "d";
  root: HTMLElement;
  callServerTool: (req: { name: string; arguments: Record<string, unknown> }) => Promise<unknown>;
  getSessionKey: () => string | null;
  getPool: () => AccountPoolPayload | null;
  setPool: (pool: AccountPoolPayload) => void;
  getActiveQuota: () => QuotaPayload | null;
  setActiveQuota: (quota: QuotaPayload) => void;
  getEffectiveAccountId: () => string | null;
  getTiboData: () => TiboMonitorPayload | null;
  isTiboChecking: () => boolean;
  refreshTibo: (force: boolean) => Promise<void>;
  refreshPool: () => Promise<unknown>;
  refreshQuota: (force: boolean) => Promise<unknown>;
  getSavedPrefs: () => UserPrefsPayload;
  getDraftPrefs: () => UserPrefsPayload;
  canSavePolicy: () => boolean;
  isPolicyDirty: () => boolean;
  saveAccountPrefs: (
    patch: Record<string, unknown>,
    opts?: { toastOnSuccess?: string; overwritePolicyDraft?: boolean },
  ) => Promise<boolean>;
  render: () => void;
}

function makeResetIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `reset-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

/**
 * Shared stateful controller for the Reset Credit Center across Sidebar and Dashboard.
 * Owns per-account confirmation/fingerprint pinning, idempotency keys, Tibo controls,
 * and mixed-save-safe policy editing so neither surface duplicates handler logic.
 */
export class ResetCreditCenterController {
  tiboDetailsOpen = false;
  policyDetailsOpen = false;
  historyOpen = false;
  busyAccountId: string | null = null;
  refreshingAll = false;
  redeemingAccountId: string | null = null;
  confirmAccountId: string | null = null;
  confirmAccountFingerprint: string | null = null;
  readonly selectedCreditByAccount: Record<string, string> = {};
  readonly redeemErrorByAccount: Record<string, string> = {};

  constructor(private readonly host: ResetCreditCenterHost) {}

  clearConfirm(): void {
    this.confirmAccountId = null;
    this.confirmAccountFingerprint = null;
  }

  renderHtml(): string {
    const saved = this.host.getSavedPrefs();
    const draft = this.host.getDraftPrefs();
    return renderResetCreditCenter({
      scope: this.host.scope,
      pool: this.host.getPool(),
      activeQuota: this.host.getActiveQuota(),
      effectiveAccountId: this.host.getEffectiveAccountId(),
      tiboData: this.host.getTiboData(),
      tiboEnabled: saved.tibo_monitor_enabled !== false,
      tiboChecking: this.host.isTiboChecking(),
      tiboDetailsOpen: this.tiboDetailsOpen,
      policyDraft: draft.reset_credit_policy,
      policyDirty: this.host.isPolicyDirty(),
      policyDetailsOpen: this.policyDetailsOpen,
      policySaveDisabled: !this.host.canSavePolicy(),
      historyOpen: this.historyOpen,
      busyAccountId: this.busyAccountId,
      refreshingAll: this.refreshingAll,
      redeemingAccountId: this.redeemingAccountId,
      confirmAccountId: this.confirmAccountId,
      selectedCreditByAccount: this.selectedCreditByAccount,
      redeemErrorByAccount: this.redeemErrorByAccount,
    });
  }

  syncDom(): void {
    const scope = this.host.scope;
    const draft = this.host.getDraftPrefs();
    const vr = (document.getElementById(`${scope}-cond-reserve`) as HTMLInputElement | null)?.value;
    if (vr !== undefined && vr !== "" && Number.isFinite(Number(vr))) {
      draft.reset_credit_policy.min_reset_credits_reserve = Number(vr);
    }
    this.host.root.querySelectorAll<HTMLSelectElement>(`[data-rc-card-select="${scope}"]`).forEach((sel) => {
      const aid = (sel.dataset.accId || "").trim();
      if (aid) this.selectedCreditByAccount[aid] = sel.value;
    });
    syncResetScenariosFromDom(draft.reset_credit_policy.scenarios, scope);
  }

  handleChange(target: HTMLElement): boolean {
    const scope = this.host.scope;
    if (target instanceof HTMLSelectElement && target.dataset.rcCardSelect === scope) {
      const aid = (target.dataset.accId || "").trim();
      if (aid) this.selectedCreditByAccount[aid] = target.value;
      return true;
    }
    const draft = this.host.getDraftPrefs();
    if (target.dataset.rcScPri === scope) {
      this.syncDom();
      sortResetScenariosByPriority(draft.reset_credit_policy.scenarios);
      this.host.render();
      return true;
    }
    if (target.dataset.rcCondPri === scope) {
      this.syncDom();
      const sIdx = Number(target.dataset.scIdx);
      const sc = draft.reset_credit_policy.scenarios[sIdx];
      if (sc) {
        sortResetConditionsByPriority(sc.conditions);
        this.host.render();
      }
      return true;
    }
    if (target.dataset.rcMetric === scope) {
      this.syncDom();
      const sIdx = Number(target.dataset.scIdx);
      const cIdx = Number(target.dataset.condIdx);
      const sc = draft.reset_credit_policy.scenarios[sIdx];
      if (sc && sc.conditions[cIdx]) {
        sc.conditions[cIdx] = defaultConditionForMetric(
          (target as HTMLSelectElement).value as ResetCreditMetric,
          sc.conditions[cIdx].priority,
        );
        this.host.render();
      }
      return true;
    }
    return false;
  }

  async redeem(targetAccId: string): Promise<void> {
    const accId = (targetAccId || "").trim();
    if (!accId || this.redeemingAccountId) return;
    this.syncDom();
    let key = loadScopedPendingRedeemKey(accId);
    if (!key) {
      key = makeResetIdempotencyKey();
      saveScopedPendingRedeemKey(key, accId);
    }
    delete this.redeemErrorByAccount[accId];
    this.redeemingAccountId = accId;
    this.host.render();
    try {
      const acc = this.host.getPool()?.accounts?.find((a) => a.id === accId);
      const expectedFp =
        (this.confirmAccountId === accId ? this.confirmAccountFingerprint : null) ||
        acc?.account_fingerprint ||
        null;
      const args: Record<string, unknown> = {
        account_id: accId,
        expected_account_id: accId,
        idempotency_key: key,
      };
      if (expectedFp) args.expected_account_fingerprint = expectedFp;
      const sk = this.host.getSessionKey();
      if (sk) args.session_key = sk;
      const chosenCard = (this.selectedCreditByAccount[accId] || "").trim();
      if (chosenCard) args.credit_id = chosenCard;
      const res = await this.host.callServerTool({
        name: MCP_TOOLS.CODEX_APP_CONSUME_RESET_CREDIT,
        arguments: args,
      });
      const toolErr = extractToolError(res);
      if (toolErr) {
        const errMsg = t("sbCreditRedeemError", { reason: toolErr });
        this.redeemErrorByAccount[accId] = errMsg;
        if (/approval|denied|permission|unknown tool|invalid|account changed|mismatch|identity/i.test(toolErr)) {
          saveScopedPendingRedeemKey(null, accId);
        }
        showToast(errMsg, true);
        return;
      }
      const data = extractStructuredPayload<ConsumeResetCreditPayload>(res);
      if (data?.pool) {
        this.host.setPool(data.pool);
      }
      const activeAccId = this.host.getEffectiveAccountId() || this.host.getPool()?.active_account_id || null;
      const returnedQuotaAcc = data?.quota?.account_id || accId;
      if (data?.quota && (!activeAccId || returnedQuotaAcc === activeAccId)) {
        this.host.setActiveQuota(data.quota);
      } else if (accId === activeAccId) {
        await this.host.refreshQuota(true);
      }
      if (!data?.pool) {
        await this.host.refreshPool();
      }
      const outcome = data?.outcome || "";
      if (outcome === "reset") {
        saveScopedPendingRedeemKey(null, accId);
        delete this.redeemErrorByAccount[accId];
        showToast(t("sbCreditOutcomeReset"));
      } else if (outcome === "nothingToReset") {
        saveScopedPendingRedeemKey(null, accId);
        delete this.redeemErrorByAccount[accId];
        showToast(t("sbCreditOutcomeNothing"));
      } else if (outcome === "noCredit") {
        saveScopedPendingRedeemKey(null, accId);
        delete this.redeemErrorByAccount[accId];
        showToast(t("sbCreditOutcomeNone"));
      } else if (outcome === "alreadyRedeemed") {
        saveScopedPendingRedeemKey(null, accId);
        delete this.redeemErrorByAccount[accId];
        showToast(t("sbCreditOutcomeAlready"));
      } else {
        const errMsg = t("sbCreditRedeemError", { reason: outcome || "Unexpected empty response" });
        this.redeemErrorByAccount[accId] = errMsg;
        showToast(errMsg, true);
      }
    } catch (err) {
      const reason = extractToolError(null, err) || t("refreshFailed");
      const errMsg = t("sbCreditRedeemError", { reason });
      this.redeemErrorByAccount[accId] = errMsg;
      if (/approval|denied|permission|unknown tool|not found|rejected|mismatch|identity/i.test(reason)) {
        saveScopedPendingRedeemKey(null, accId);
      }
      showToast(errMsg, true);
    } finally {
      this.redeemingAccountId = null;
      this.clearConfirm();
      this.host.render();
    }
  }

  async handleClick(button: HTMLButtonElement): Promise<boolean> {
    const scope = this.host.scope;
    const saved = this.host.getSavedPrefs();
    const draft = this.host.getDraftPrefs();

    if (button.dataset.rcPolicyDetails === scope) {
      this.syncDom();
      this.policyDetailsOpen = !this.policyDetailsOpen;
      this.host.render();
      return true;
    }
    if (button.dataset.rcAutoPolicyToggle === scope) {
      this.syncDom();
      const nextAllow = !saved.reset_credit_policy.allow_model_auto_use;
      draft.reset_credit_policy.allow_model_auto_use = nextAllow;
      if (nextAllow) this.policyDetailsOpen = true;
      this.host.render();
      // Only toggle allow_model_auto_use on the saved policy — never accidentally flush unsaved scenarios/reserve.
      void this.host.saveAccountPrefs(
        {
          reset_credit_policy: {
            ...saved.reset_credit_policy,
            allow_model_auto_use: nextAllow,
          },
        },
        { toastOnSuccess: t("intelInstantSaved"), overwritePolicyDraft: false },
      );
      return true;
    }
    if (button.dataset.rcTiboDetails === scope) {
      this.tiboDetailsOpen = !this.tiboDetailsOpen;
      this.host.render();
      return true;
    }
    if (button.dataset.rcTiboToggle === scope) {
      const nextTibo = !(saved.tibo_monitor_enabled !== false);
      draft.tibo_monitor_enabled = nextTibo;
      saved.tibo_monitor_enabled = nextTibo;
      this.host.render();
      void this.host.saveAccountPrefs(
        { tibo_monitor_enabled: nextTibo },
        { toastOnSuccess: t("intelInstantSaved"), overwritePolicyDraft: false },
      );
      return true;
    }
    if (button.dataset.rcTiboCheck === scope) {
      triggerButtonSpin(button);
      await this.host.refreshTibo(true);
      showToast(t("updated"));
      return true;
    }
    if (button.dataset.rcHistoryToggle === scope) {
      this.historyOpen = !this.historyOpen;
      this.host.render();
      return true;
    }
    if (button.dataset.rcRefreshAll === scope) {
      if (this.refreshingAll) return true;
      triggerButtonSpin(button);
      this.refreshingAll = true;
      this.host.render();
      try {
        const args: Record<string, unknown> = { refresh_all: true };
        const sk = this.host.getSessionKey();
        if (sk) args.session_key = sk;
        const res = await this.host.callServerTool({
          name: MCP_TOOLS.CODEX_APP_ACCOUNTS_STATUS,
          arguments: args,
        });
        const err = extractToolError(res);
        if (err) {
          showToast(err, true);
        } else {
          const data = extractStructuredPayload<AccountPoolPayload>(res);
          if (data) this.host.setPool(data);
          await this.host.refreshQuota(true);
          showToast(t("updated"));
        }
      } catch (err) {
        showToast(extractToolError(null, err) || t("refreshFailed"), true);
      } finally {
        this.refreshingAll = false;
        this.host.render();
      }
      return true;
    }
    if (button.dataset.rcRefreshAcc === scope) {
      const aid = (button.dataset.accId || "").trim();
      if (!aid || this.busyAccountId || this.refreshingAll) return true;
      this.busyAccountId = aid;
      this.host.render();
      try {
        const args: Record<string, unknown> = { refresh_account_id: aid };
        const sk = this.host.getSessionKey();
        if (sk) args.session_key = sk;
        const res = await this.host.callServerTool({
          name: MCP_TOOLS.CODEX_APP_ACCOUNTS_STATUS,
          arguments: args,
        });
        const err = extractToolError(res);
        if (err) {
          showToast(err, true);
        } else {
          const data = extractStructuredPayload<AccountPoolPayload & { refresh_error?: string; quota_refreshed?: boolean }>(res);
          if (data) {
            this.host.setPool(data);
            if (data.quota_refreshed === false && data.refresh_error) showToast(data.refresh_error, true);
            else showToast(t("agyToastRefreshed"));
          }
          if (aid === this.host.getEffectiveAccountId() || aid === this.host.getPool()?.active_account_id) {
            void this.host.refreshQuota(true);
          }
        }
      } catch (err) {
        showToast(extractToolError(null, err) || t("refreshFailed"), true);
      } finally {
        this.busyAccountId = null;
        this.host.render();
      }
      return true;
    }
    if (button.dataset.rcOpenRedeem === scope) {
      const aid = (button.dataset.accId || "").trim();
      if (aid) {
        const acc = this.host.getPool()?.accounts?.find((a) => a.id === aid);
        this.confirmAccountId = aid;
        this.confirmAccountFingerprint = acc?.account_fingerprint ?? null;
        this.host.render();
      }
      return true;
    }
    if (button.dataset.rcCancelRedeem === scope) {
      this.clearConfirm();
      this.host.render();
      return true;
    }
    if (button.dataset.rcConfirmRedeem === scope) {
      const aid = (button.dataset.accId || "").trim();
      if (aid) await this.redeem(aid);
      return true;
    }
    if (button.dataset.rcClearPending === scope) {
      const aid = (button.dataset.accId || "").trim();
      if (aid) {
        saveScopedPendingRedeemKey(null, aid);
        delete this.redeemErrorByAccount[aid];
        this.host.render();
      }
      return true;
    }
    if (button.dataset.rcPolicyDiscard === scope) {
      draft.reset_credit_policy = structuredClone(saved.reset_credit_policy);
      this.host.render();
      return true;
    }
    if (button.dataset.rcPolicySave === scope) {
      if (!this.host.canSavePolicy()) return true;
      this.syncDom();
      const pol = draft.reset_credit_policy;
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
        return true;
      }
      await this.host.saveAccountPrefs(
        {
          reset_credit_policy: {
            allow_model_auto_use: Boolean(pol.allow_model_auto_use),
            min_reset_credits_reserve: Math.round(reserve),
            scenarios,
          },
        },
        { overwritePolicyDraft: true },
      );
      this.host.render();
      return true;
    }
    if (button.dataset.rcAddSc === scope) {
      this.syncDom();
      const list = draft.reset_credit_policy.scenarios;
      if (list.length < 12) {
        list.push({
          id: `sc-${Date.now().toString(36)}`,
          name: "",
          enabled: true,
          priority: 1,
          conditions: [defaultConditionForMetric("primary_remaining_percent", 1)],
        });
        this.host.render();
      }
      return true;
    }
    if (button.dataset.rcPreset && button.dataset.rcPrefix === scope) {
      this.syncDom();
      const list = draft.reset_credit_policy.scenarios;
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
        this.host.render();
      }
      return true;
    }
    if (button.dataset.rcDelSc === scope) {
      this.syncDom();
      const sIdx = Number(button.dataset.scIdx);
      const list = draft.reset_credit_policy.scenarios;
      if (list.length > 1 && sIdx >= 0 && sIdx < list.length) {
        list.splice(sIdx, 1);
        this.host.render();
      }
      return true;
    }
    if (button.dataset.rcAddCond === scope) {
      this.syncDom();
      const sIdx = Number(button.dataset.scIdx);
      const sc = draft.reset_credit_policy.scenarios[sIdx];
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
        this.host.render();
      }
      return true;
    }
    if (button.dataset.rcDelCond === scope) {
      this.syncDom();
      const sIdx = Number(button.dataset.scIdx);
      const cIdx = Number(button.dataset.condIdx);
      const sc = draft.reset_credit_policy.scenarios[sIdx];
      if (sc && sc.conditions.length > 1 && cIdx >= 0 && cIdx < sc.conditions.length) {
        sc.conditions.splice(cIdx, 1);
        this.host.render();
      }
      return true;
    }
    return false;
  }
}
