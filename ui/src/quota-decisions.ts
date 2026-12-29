import type { App } from "@modelcontextprotocol/ext-apps";
import { t } from "./i18n.js";
import { ICONS } from "./icons.js";
import { formatPublicToolName, MCP_TOOLS } from "./tool-names.js";
import {
  copyWithFeedback,
  escapeHtml,
  extractStructuredPayload,
  showToast,
  type QuotaDecisionAction,
  type QuotaDecisionRecord,
  type QuotaDecisionResolvePayload,
  type QuotaDecisionsListPayload,
} from "./shared.js";

export const QUOTA_DECISIONS_CSS = `
.qd-stack { display: grid; gap: 8px; }
.qd-card {
  display: grid; gap: 7px; padding: 10px 11px;
  border-radius: var(--fg-radius-md);
  border: 1px solid color-mix(in srgb, var(--fg-warn) 46%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 8%, var(--fg-surface));
  font-size: var(--fg-fs-xs); line-height: 1.45; color: var(--fg-text);
}
.qd-card.is-err {
  border-color: color-mix(in srgb, var(--fg-err) 50%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 9%, var(--fg-surface));
}
.qd-card.is-ok {
  border-color: color-mix(in srgb, var(--fg-ok) 48%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 9%, var(--fg-surface));
}
.qd-card.is-info {
  border-color: color-mix(in srgb, var(--fg-accent) 46%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 8%, var(--fg-surface));
}
.qd-head {
  display: flex; align-items: center; justify-content: space-between;
  gap: 6px; flex-wrap: wrap;
}
.qd-title {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold);
}
.qd-badges { display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.qd-badge {
  font-size: 10px; font-weight: var(--fg-w-semibold);
  padding: 1px 6px; border-radius: 999px;
  border: 1px solid var(--fg-border-strong);
  background: var(--fg-surface-2); color: var(--fg-muted);
}
.qd-badge.is-err { color: var(--fg-err); border-color: color-mix(in srgb, var(--fg-err) 40%, var(--fg-border)); }
.qd-badge.is-warn { color: var(--fg-warn); border-color: color-mix(in srgb, var(--fg-warn) 42%, var(--fg-border)); }
.qd-badge.is-ok { color: var(--fg-ok); border-color: color-mix(in srgb, var(--fg-ok) 42%, var(--fg-border)); }
.qd-badge.is-info { color: var(--fg-accent); border-color: color-mix(in srgb, var(--fg-accent) 42%, var(--fg-border)); }
.qd-meta {
  display: flex; flex-wrap: wrap; gap: 6px 10px;
  color: var(--fg-muted); font-size: var(--fg-fs-xs);
}
.qd-preview {
  color: var(--fg-muted); font-size: var(--fg-fs-xs);
  overflow: hidden; text-overflow: ellipsis;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  word-break: break-word;
}
.qd-note {
  font-size: var(--fg-fs-xs); color: var(--fg-text);
  padding: 5px 8px; border-radius: var(--fg-radius-sm);
  background: color-mix(in srgb, var(--fg-surface) 72%, transparent);
  border: 1px solid var(--fg-border);
}
.qd-actions {
  display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
}
.qd-foot {
  font-size: 10px; color: var(--fg-subtle);
}
`;

export interface QuotaDecisionsControllerOptions {
  app: App;
  getSessionKey: () => string | null;
  shouldPoll?: () => boolean;
  onStateChange?: () => void;
  onResolved?: (payload: QuotaDecisionResolvePayload) => void;
}

function formatCountdown(resetsAt: number | null | undefined, resetsAtIso: string | null | undefined): string {
  if (typeof resetsAt === "number" && Number.isFinite(resetsAt) && resetsAt > 0) {
    const diffSec = Math.round(resetsAt - Date.now() / 1000);
    if (diffSec <= 0) return t("qdResetImminent");
    const h = Math.floor(diffSec / 3600);
    const m = Math.max(1, Math.ceil((diffSec % 3600) / 60));
    const span = h > 0 ? `${h}h ${m}m` : `${m}m`;
    return t("qdResetIn", { time: span });
  }
  if (resetsAtIso) return resetsAtIso;
  return t("qdResetUnknown");
}

function buildResumePrompt(d: QuotaDecisionRecord): string {
  const parts = [
    d.source === "codex" ? "Codex quota has recovered." : "AGY quota has recovered.",
    `Continue the interrupted ${d.stage || "task"} (decision_id=${d.decision_id}${d.thread_id ? `, thread_id=${d.thread_id}` : ""}).`,
  ];
  if (d.prompt_preview) parts.push(`Original task: ${d.prompt_preview}`);
  if (d.cwd) parts.push(`Workspace: ${d.cwd}`);
  parts.push("Check git status/diff first to avoid duplicating partial edits, then finish the remaining scope.");
  return parts.join(" ");
}

export class QuotaDecisionsController {
  private readonly app: App;
  private readonly getSessionKey: () => string | null;
  private readonly shouldPoll?: () => boolean;
  private readonly onStateChange?: () => void;
  private readonly onResolved?: (payload: QuotaDecisionResolvePayload) => void;

  public decisions: QuotaDecisionRecord[] = [];
  public loadError = false;

  private hostEl: HTMLElement | null = null;
  private lastHtml = "";
  private lastSig = "";
  private pollTimer: number | null = null;
  private fetchSeq = 0;
  private busyDecisionIds = new Set<string>();
  private pollErrorCount = 0;
  private disposed = false;

  constructor(options: QuotaDecisionsControllerOptions) {
    this.app = options.app;
    this.getSessionKey = options.getSessionKey;
    this.shouldPoll = options.shouldPoll;
    this.onStateChange = options.onStateChange;
    this.onResolved = options.onResolved;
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
    if (document.hidden || (this.shouldPoll && !this.shouldPoll())) return;
    const hasActive = this.getVisibleDecisions().some(
      (d) => d.state === "pending" || d.state === "waiting_reset" || d.state === "resuming",
    );
    const baseMs = hasActive ? 5000 : 25000;
    const delayMs = Math.min(60000, baseMs * Math.pow(2, Math.min(3, this.pollErrorCount)));
    this.pollTimer = window.setTimeout(() => {
      this.pollTimer = null;
      if (this.disposed) return;
      if (!document.hidden) {
        void this.fetchDecisions(true).finally(() => this.syncPolling());
      }
    }, delayMs);
  }

  public getVisibleDecisions(): QuotaDecisionRecord[] {
    const nowSec = Date.now() / 1000;
    return this.decisions.filter((d) => {
      if (
        d.state === "pending" ||
        d.state === "waiting_reset" ||
        d.state === "resuming" ||
        d.state === "ready_to_resume" ||
        d.state === "action_failed"
      ) {
        return true;
      }
      if (d.state === "resolved" && d.resumed_job_id && d.resolved_at && nowSec - d.resolved_at < 300) {
        return true;
      }
      return false;
    });
  }

  public onSessionKeyChanged(): void {
    this.fetchSeq += 1;
    this.decisions = [];
    this.lastSig = "";
    this.render(true);
    void this.fetchDecisions(true);
  }

  public getContextDecisions(
    targetSessionKey?: string | null,
    opts?: { excludeCodex?: boolean },
  ): QuotaDecisionRecord[] {
    const nowSec = Date.now() / 1000;
    const key = targetSessionKey !== undefined ? targetSessionKey : this.getSessionKey();
    return this.decisions.filter((d) => {
      if (opts?.excludeCodex && d.source === "codex") {
        return false;
      }
      if (d.session_key && d.session_key !== key) {
        return false;
      }
      if (
        d.state === "pending" ||
        d.state === "waiting_reset" ||
        d.state === "resuming" ||
        d.state === "ready_to_resume" ||
        d.state === "action_failed"
      ) {
        return true;
      }
      if (
        (d.state === "resolved" || d.state === "cancelled") &&
        d.choice &&
        d.resolved_by !== "chat" &&
        d.resolved_at &&
        nowSec - d.resolved_at < 600
      ) {
        return true;
      }
      return false;
    });
  }

  public getContextLines(
    targetSessionKey?: string | null,
    opts?: { excludeCodex?: boolean },
  ): string[] {
    const lines: string[] = [];
    for (const d of this.getContextDecisions(targetSessionKey, opts).slice(0, 6)) {
      const choicePart = d.choice ? ` choice=${d.choice}` : "";
      const jobPart = d.resumed_job_id ? ` resumed_job=${d.resumed_job_id}` : "";
      const choicesPart =
        d.state === "pending" && d.available_choices.length
          ? ` choices=${d.available_choices.join(",")}`
          : "";
      const note =
        d.state === "pending"
          ? `Use ${MCP_TOOLS.RESOLVE_QUOTA_DECISION}(decision_id="${d.decision_id}", action=..., expected_revision=${d.revision}) when the user decides in chat so the sidebar card syncs atomically.`
          : d.state === "waiting_reset"
            ? "User already chose wait_for_reset (do NOT ask again or fall back locally)."
            : d.state === "cancelled"
              ? `Already cancelled via ${d.resolved_by || "sidebar"} (do NOT retry or ask again).`
              : d.state === "resolved" && d.choice
                ? d.choice === "manual_resume"
                  ? `Already paused via ${d.resolved_by || "sidebar"} with choice=manual_resume (do NOT ask again, call schedule, or fall back locally; resume only when the user manually replies to continue).`
                  : `Already resolved via ${d.resolved_by || "sidebar"} with choice=${d.choice} (honor once, do NOT ask again).`
                : d.state === "ready_to_resume"
                  ? "Quota recovered and ready to resume."
                  : "";
      lines.push(
        `quota_decision(id=${d.decision_id}; rev=${d.revision}; source=${d.source}; state=${d.state};${choicePart}${jobPart}${choicesPart}) | ${note}`.trim(),
      );
    }
    return lines;
  }

  public getStateSignature(): string {
    return this.getContextDecisions()
      .map((d) => `${d.decision_id}:${d.revision}:${d.state}:${d.choice || ""}:${d.resumed_job_id || ""}`)
      .join("|");
  }

  public async fetchDecisions(silent = false): Promise<void> {
    if (this.disposed) return;
    if (this.shouldPoll && !this.shouldPoll()) {
      this.stopPolling();
      if (this.decisions.length) {
        this.decisions = [];
        this.render(true);
      }
      return;
    }
    const reqSeq = ++this.fetchSeq;
    const reqSessionKey = this.getSessionKey() || null;
    try {
      const args: Record<string, unknown> = { include_resolved: true };
      if (reqSessionKey) args.session_key = reqSessionKey;
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.APP_QUOTA_DECISIONS,
        arguments: args,
      });
      if (this.disposed || reqSeq !== this.fetchSeq || (this.getSessionKey() || null) !== reqSessionKey) return;
      if (res?.isError) {
        this.loadError = true;
        this.pollErrorCount += 1;
      } else {
        const data = extractStructuredPayload<QuotaDecisionsListPayload>(res);
        if (data && Array.isArray(data.decisions)) {
          this.decisions = data.decisions;
          this.loadError = false;
          this.pollErrorCount = 0;
        } else {
          this.loadError = true;
          this.pollErrorCount += 1;
        }
      }
    } catch {
      if (!this.disposed && reqSeq === this.fetchSeq) {
        this.loadError = true;
        this.pollErrorCount += 1;
      }
    } finally {
      if (!this.disposed && reqSeq === this.fetchSeq) {
        const nextSig = this.getStateSignature();
        const changed = nextSig !== this.lastSig;
        this.lastSig = nextSig;
        this.render(!silent || changed);
        if (changed) {
          this.onStateChange?.();
        }
        this.syncPolling();
      }
    }
  }

  public async handleClick(button: HTMLButtonElement): Promise<boolean> {
    const action = button.dataset.qdAction;
    const decisionId = button.dataset.qdId || "";
    if (!action || !decisionId) return false;

    if (action === "copy-resume") {
      const rec = this.decisions.find((d) => d.decision_id === decisionId);
      if (rec) {
        await copyWithFeedback(buildResumePrompt(rec), t("qdCopiedResumeToast"));
      }
      return true;
    }

    if (this.busyDecisionIds.has(decisionId)) return true;
    const rec = this.decisions.find((d) => d.decision_id === decisionId);
    this.busyDecisionIds.add(decisionId);
    this.render(true);
    try {
      const sessionKey = this.getSessionKey();
      const args: Record<string, unknown> = {
        decision_id: decisionId,
        action: action as QuotaDecisionAction,
      };
      if (rec?.revision) args.expected_revision = rec.revision;
      if (sessionKey) args.session_key = sessionKey;
      const res = await this.app.callServerTool({
        name: MCP_TOOLS.APP_RESOLVE_QUOTA_DECISION,
        arguments: args,
      });
      if (this.disposed) return true;
      const payload = !res?.isError ? extractStructuredPayload<QuotaDecisionResolvePayload>(res) : null;
      if (!payload) {
        showToast(t("qdResolveFailedToast"), true);
      } else if (payload.outcome === "accepted") {
        showToast(payload.next_hint || t("qdResolvedAcceptedToast"));
        this.onResolved?.(payload);
      } else if (payload.outcome === "already_resolved") {
        showToast(t("qdAlreadyResolvedToast"));
      } else if (payload.outcome === "conflict") {
        showToast(t("qdConflictToast"), true);
      } else if (payload.outcome === "unavailable") {
        showToast(t("qdUnavailableToast"), true);
      } else if (payload.outcome === "stale") {
        showToast(t("qdStaleToast"), true);
      } else {
        showToast(t("qdResolveFailedToast"), true);
      }
      await this.fetchDecisions(true);
    } catch {
      if (!this.disposed) {
        this.loadError = true;
        showToast(t("qdResolveFailedToast"), true);
      }
    } finally {
      this.busyDecisionIds.delete(decisionId);
      if (!this.disposed) {
        this.render(true);
      }
    }
    return true;
  }

  private renderActionLabel(d: QuotaDecisionRecord, choice: string): string {
    if (choice === "wait_for_reset") {
      return d.can_auto_resume ? t("qdBtnWaitAutoResume") : t("qdBtnWaitReset");
    }
    if (choice === "handback_local") return t("qdBtnHandbackLocal");
    if (choice === "manual_resume") return t("qdBtnManualResume");
    if (choice === "offload_to_codex") return t("qdBtnOffloadCodex");
    if (choice === "switch_secondary_pool") return t("qdBtnSwitchSecondary");
    if (choice === "cancel_task") return t("qdBtnCancelTask");
    return choice;
  }

  private renderCard(d: QuotaDecisionRecord): string {
    const busy = this.busyDecisionIds.has(d.decision_id);
    const isCodex = d.source === "codex";
    const sourceBadge = isCodex ? t("qdSourceCodex") : t("qdSourceAgy");
    const resetText = formatCountdown(d.resets_at, d.resets_at_iso);

    let cardTone = isCodex ? "" : "is-err";
    let stateLabel = t("qdStatePending");
    let stateCls = "is-warn";
    if (d.state === "waiting_reset") {
      cardTone = "is-info";
      stateLabel = t("qdStateWaiting");
      stateCls = "is-info";
    } else if (d.state === "resuming") {
      cardTone = "is-info";
      stateLabel = t("qdStateResuming");
      stateCls = "is-info";
    } else if (d.state === "ready_to_resume") {
      cardTone = "is-ok";
      stateLabel = t("qdStateReady");
      stateCls = "is-ok";
    } else if (d.state === "resolved") {
      cardTone = "is-ok";
      stateLabel = t("qdStateResumed");
      stateCls = "is-ok";
    } else if (d.state === "action_failed") {
      cardTone = "is-err";
      stateLabel = t("qdStateFailed");
      stateCls = "is-err";
    }

    const title = isCodex ? t("qdTitleCodex") : t("qdTitleAgy");
    const scopeText = d.session_key ? (d.stage ? `${d.stage}` : "") : t("qdScopeAccount");
    const previewHtml = d.prompt_preview
      ? `<div class="qd-preview">${escapeHtml(d.prompt_preview)}</div>`
      : "";

    let noteHtml = "";
    if (d.state === "waiting_reset") {
      const waitMsg = d.can_auto_resume ? t("qdWaitingAutoNote") : t("qdWaitingMonitorNote");
      noteHtml = `<div class="qd-note">${escapeHtml(waitMsg)}</div>`;
    } else if (d.state === "resuming") {
      noteHtml = `<div class="qd-note">${escapeHtml(t("qdResumingNote"))}</div>`;
    } else if (d.state === "ready_to_resume") {
      noteHtml = `<div class="qd-note">${escapeHtml(d.resolution_note || t("qdReadyNote"))}</div>`;
    } else if (d.state === "resolved" && d.resumed_job_id) {
      noteHtml = `<div class="qd-note">${escapeHtml(t("qdResumedJobNote", { job: d.resumed_job_id }))}</div>`;
    } else if (d.state === "action_failed") {
      noteHtml = `<div class="qd-note">${escapeHtml(d.resolution_note || t("qdActionFailedNote"))}</div>`;
    } else if (d.agy_exhausted && isCodex) {
      noteHtml = `<div class="qd-note">${escapeHtml(t("qdDualExhaustedNote"))}</div>`;
    }

    let actionsHtml = "";
    if (d.state === "pending") {
      const btns = d.available_choices.map((choice) => {
        const isPrimary = choice === d.recommended_choice && choice !== "cancel_task";
        const cls = isPrimary ? "btn btn-primary" : "btn btn-subtle";
        return `<button type="button" class="${cls}" data-qd-action="${escapeHtml(choice)}" data-qd-id="${escapeHtml(d.decision_id)}" ${busy ? "disabled" : ""}>${escapeHtml(this.renderActionLabel(d, choice))}</button>`;
      });
      actionsHtml = `<div class="qd-actions">${btns.join("")}</div>`;
    } else if (d.state === "waiting_reset") {
      actionsHtml = `<div class="qd-actions">
        <button type="button" class="btn btn-subtle" data-qd-action="cancel_task" data-qd-id="${escapeHtml(d.decision_id)}" ${busy ? "disabled" : ""}>${escapeHtml(t("qdBtnCancelWait"))}</button>
      </div>`;
    } else if (d.state === "ready_to_resume" || d.state === "action_failed") {
      actionsHtml = `<div class="qd-actions">
        <button type="button" class="btn btn-primary" data-qd-action="copy-resume" data-qd-id="${escapeHtml(d.decision_id)}">${ICONS.copy}<span>${escapeHtml(t("qdBtnCopyResume"))}</span></button>
        <button type="button" class="btn btn-subtle" data-qd-action="dismiss" data-qd-id="${escapeHtml(d.decision_id)}" ${busy ? "disabled" : ""}>${escapeHtml(t("qdBtnDismiss"))}</button>
      </div>`;
    }

    return `<div class="qd-card ${cardTone}" role="region" aria-label="${escapeHtml(title)}">
      <div class="qd-head">
        <span class="qd-title">${ICONS.bolt}<span>${escapeHtml(title)}</span></span>
        <span class="qd-badges">
          <span class="qd-badge ${isCodex ? "is-warn" : "is-err"}">${escapeHtml(sourceBadge)}</span>
          <span class="qd-badge ${stateCls}">${escapeHtml(stateLabel)}</span>
        </span>
      </div>
      <div class="qd-meta mono tabular">
        <span>${escapeHtml(resetText)}</span>
        ${scopeText ? `<span>${escapeHtml(scopeText)}</span>` : ""}
        ${d.tool ? `<span>${escapeHtml(formatPublicToolName(d.tool))}</span>` : ""}
      </div>
      ${previewHtml}
      ${noteHtml}
      ${actionsHtml}
      <div class="qd-foot">${escapeHtml(t("qdSyncFoot"))}</div>
    </div>`;
  }

  public render(force = false): void {
    if (!this.hostEl) return;
    const visible = this.getVisibleDecisions();
    let html = "";
    if (visible.length > 0) {
      const offlineBanner = this.loadError
        ? `<div class="qd-card is-err" role="status"><div class="qd-note">${escapeHtml(t("qdOfflineHint"))}</div></div>`
        : "";
      html = `<div class="qd-stack">${offlineBanner}${visible.map((d) => this.renderCard(d)).join("")}</div>`;
    }
    if (!force && html === this.lastHtml) return;
    this.lastHtml = html;
    this.hostEl.innerHTML = html;
  }
}
