import "./zod-csp.js";
import { App } from "@modelcontextprotocol/ext-apps";
import { onLangChange, t, toggleLang } from "./i18n.js";
import { renderLightMarkdown } from "./markdown.js";
import {
  PROGRESS_UI_CSS,
  formatTokenScopeLabel,
  renderCallProgressBlock,
  renderCallStepsBlock,
  renderTaskRoleChip,
} from "./progress-ui.js";
import {
  APP_VERSION,
  applyThemeFromContext,
  bindThemeLifecycle,
  cacheHitRate,
  CODEX_MARK_SVG,
  copyWithFeedback,
  escapeHtml,
  extractStructuredPayload,
  formatDuration,
  formatTokens,
  FROSTED_BASE_CSS,
  installFloatingTooltips,
  openFileInAuxPane,
  renderColorizedDiff,
  renderEffortPips,
  renderFileChips,
  renderLangButton,
  renderModelBadge,
  renderTokenBreakdown,
  renderTokenVial,
  shortCwd,
  type CodexCallPayload,
} from "./shared.js";

const CARD_CSS = `
${FROSTED_BASE_CSS}
${PROGRESS_UI_CSS}
body { background: transparent; padding: 3px; }
.card-shell {
  overflow: hidden;
  border-color: var(--fg-border-strong);
}
.card-body { display: grid; gap: 10px; padding: 12px 14px; }
.card-top {
  display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px 12px;
  padding-bottom: 8px; border-bottom: 1px solid var(--fg-border);
}
.brand-mark { display: inline-flex; align-items: center; gap: 6px; font-weight: var(--fg-w-semibold); letter-spacing: .03em; font-size: var(--fg-fs-base); }
.card-right { font-size: var(--fg-fs-xs); color: var(--fg-muted); }
.prompt-line { color: var(--fg-muted); font-size: var(--fg-fs-base); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.vial-row { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 10px; }
.vial-row .vial-track { flex: 1 1 90px; }
.vial-total { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.card-details { border-top: 1px solid var(--fg-border); padding-top: 8px; }
.card-details > summary { cursor: pointer; font-weight: var(--fg-w-medium); font-size: var(--fg-fs-sm); color: var(--fg-muted); user-select: none; transition: color 140ms ease; }
.card-details > summary:hover { color: var(--fg-text); }
.detail-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; margin: 8px 0; }
.card-meta { margin: 0 0 8px; display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 5px 12px; font-size: var(--fg-fs-sm); }
.card-meta dt { color: var(--fg-subtle); }
.card-meta dd { margin: 0; overflow-wrap: anywhere; }
.err-box {
  padding: 8px 10px; border-radius: var(--fg-radius-sm);
  color: var(--fg-err);
  background: color-mix(in srgb, var(--fg-err) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--fg-err) 22%, transparent);
  font-size: var(--fg-fs-sm); line-height: var(--fg-lh-base); overflow-wrap: anywhere;
}
`;

const root = document.getElementById("app") as HTMLDivElement;
const style = document.createElement("style");
style.textContent = CARD_CSS;
document.head.append(style);

interface CallInput {
  model?: string;
  reasoning_effort?: string;
  sandbox?: string;
  cwd?: string;
  prompt?: string;
}

type CardState =
  | { kind: "idle" }
  | { kind: "loading"; args: CallInput }
  | { kind: "result"; raw: Parameters<NonNullable<App["ontoolresult"]>>[0] }
  | { kind: "cancelled"; reason?: string };

let state: CardState = { kind: "idle" };
let lastInputArgs: CallInput = {};
let resultCwd = "";
let resultThreadId = "";
let lastOutputText = "";
let activeTabIndex = 0;
let detailsOpen = false;
let planExpanded = false;
let activeTimer: number | undefined;
let elapsedOrigin = 0;

type CardStatus = "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED" | "HANDED_BACK" | "WAITING_RESET";

function statusLabel(status: CardStatus): string {
  if (status === "RUNNING") return t("cardRunning");
  if (status === "COMPLETED") return t("cardCompleted");
  if (status === "HANDED_BACK") return t("cardHandedBack");
  if (status === "WAITING_RESET") return t("cardWaitingReset");
  if (status === "FAILED") return t("cardFailed");
  return t("cardCancelled");
}

function renderCard(
  data: CodexCallPayload,
  status: CardStatus,
  body: string,
  elapsedHtml: string,
): void {
  const isRunning = status === "RUNNING";
  const statusClass =
    isRunning
      ? "pill-run"
      : status === "COMPLETED"
        ? "pill-ok"
        : status === "HANDED_BACK" || status === "WAITING_RESET"
          ? "pill"
          : "pill-err";
  const cwd = data.cwd || lastInputArgs.cwd || "";
  root.innerHTML = `
    <div class="fg-shell card-shell">
      <div class="card-body">
        <div class="card-top">
          <div class="controls">
            <span class="brand-mark">${CODEX_MARK_SVG} CODEX</span>
            <span class="pill ${statusClass}"><span class="dot ${isRunning ? "dot-pulse" : ""}"></span>${escapeHtml(statusLabel(status))}</span>
            ${renderTaskRoleChip({ tool: data.tool || "" })}
            ${renderModelBadge(data.model || lastInputArgs.model)}
            ${renderEffortPips(data.reasoning_effort || lastInputArgs.reasoning_effort)}
            ${data.sandbox ? `<span class="pill pill-mono">${escapeHtml(data.sandbox)}</span>` : ""}
          </div>
          <div class="controls card-right mono tabular">
            ${cwd ? `<span title="${escapeHtml(cwd)}">${escapeHtml(shortCwd(cwd))}</span>` : ""}
            <span>${elapsedHtml}</span>
            ${renderLangButton()}
          </div>
        </div>
        ${body}
      </div>
    </div>`;
}

function startTimer(elapsed = 0): void {
  window.clearInterval(activeTimer);
  const clock = document.getElementById("live-elapsed");
  if (!clock) return;
  elapsedOrigin = performance.now() - elapsed;
  activeTimer = window.setInterval(() => {
    const el = document.getElementById("live-elapsed");
    if (el) el.textContent = formatDuration(performance.now() - elapsedOrigin);
  }, 200);
}

function renderDetails(data: CodexCallPayload, output: string): string {
  const count = data.changed_files?.length ?? 0;
  const tabLabels = [t("tabSummary"), t("tabDiff"), t("tabMeta")];
  return `
    <details class="card-details" id="card-details" ${detailsOpen ? "open" : ""}>
      <summary>${escapeHtml(t("details"))}${count ? ` · ${escapeHtml(t("filesChanged", { n: count }))}` : ""}</summary>
      <div class="detail-head">
        <div class="segmented" role="tablist" aria-label="${escapeHtml(t("details"))}">
          ${tabLabels
            .map(
              (label, i) => `<button type="button" class="seg-btn" role="tab"
            id="tab-${i}" data-tab-idx="${i}" aria-controls="detail-${i}" aria-selected="${i === activeTabIndex}" tabindex="${i === activeTabIndex ? 0 : -1}">${escapeHtml(label)}</button>`,
            )
            .join("")}
        </div>
        ${output ? `<button type="button" class="btn btn-subtle" id="copy-summary">${escapeHtml(t("copySummary"))}</button>` : ""}
      </div>
      <div id="detail-0" role="tabpanel" aria-labelledby="tab-0" tabindex="0" ${activeTabIndex !== 0 ? "hidden" : ""}>
        ${output ? renderLightMarkdown(output) : `<span class="muted">${escapeHtml(t("noOutput"))}</span>`}
      </div>
      <div id="detail-1" role="tabpanel" aria-labelledby="tab-1" tabindex="0" ${activeTabIndex !== 1 ? "hidden" : ""}>
        ${
          data.diff_stat?.trim()
            ? renderColorizedDiff(data.diff_stat)
            : `<span class="muted">${escapeHtml(count ? t("noDiff") : t("noFileChanges"))}</span>`
        }
      </div>
      <div id="detail-2" role="tabpanel" aria-labelledby="tab-2" tabindex="0" ${activeTabIndex !== 2 ? "hidden" : ""}>
        <dl class="card-meta">
          <dt>${escapeHtml(t("metaProtocol"))}</dt><dd class="mono">${escapeHtml(t("metaProtocolVal"))}</dd>
          <dt>${escapeHtml(t("metaThread"))}</dt><dd class="controls"><span class="mono">${escapeHtml(resultThreadId || "—")}</span>
            ${resultThreadId ? `<button type="button" class="btn" id="copy-thread">${escapeHtml(t("copyThread"))}</button>` : ""}</dd>
          <dt>${escapeHtml(t("metaCwd"))}</dt><dd class="mono">${escapeHtml(resultCwd || "—")}</dd>
          <dt>${escapeHtml(t("metaTurn"))}</dt><dd class="mono">${escapeHtml(data.turn_id || "—")}</dd>
        </dl>
        <div class="tokens">${renderTokenBreakdown(data.token_usage)}</div>
      </div>
    </details>`;
}

function renderLoading(args: CallInput): void {
  state = { kind: "loading", args };
  lastInputArgs = args;
  const prompt = escapeHtml(args.prompt);
  renderCard(
    args,
    "RUNNING",
    prompt ? `<div class="prompt-line" title="${prompt}">${prompt}</div>` : "",
    '<span id="live-elapsed">0ms</span>',
  );
  startTimer(0);
}

function renderResult(result: Parameters<NonNullable<App["ontoolresult"]>>[0]): void {
  state = { kind: "result", raw: result };
  window.clearInterval(activeTimer);
  const payload = extractStructuredPayload<CodexCallPayload>(result);
  const data = { ...payload, ...payload?.result };
  const status: CardStatus =
    data.status === "cancelled"
      ? "CANCELLED"
      : data.status === "handed_back" || data.status === "withdrawn_to_antigravity"
        ? "HANDED_BACK"
        : data.status === "waiting_reset"
          ? "WAITING_RESET"
          : result.isError || data.status === "failed"
            ? "FAILED"
            : data.status === "running"
              ? "RUNNING"
              : "COMPLETED";
  const firstText = result.content?.find(
    (block: { type?: string; text?: string }) => block.type === "text",
  );
  const output = data.text || data.summary_preview || data.error || firstText?.text || "";
  resultCwd = data.cwd || lastInputArgs.cwd || "";
  resultThreadId = data.thread_id || "";
  lastOutputText = output;
  const elapsed = formatDuration(data.duration_ms ?? data.elapsed_ms);
  const usage = data.token_usage;
  const cardProgressRec = {
    call_id: data.job_id || "card",
    tool: data.tool || "",
    status: data.status || (status === "RUNNING" ? "running" : "completed"),
    sandbox: data.sandbox || lastInputArgs.sandbox || "",
    cwd: resultCwd,
    prompt_preview: data.prompt_preview || lastInputArgs.prompt || "",
    progress_note: data.progress_note,
    steps: data.steps,
    step_count: data.step_count,
    progress_revision: data.progress_revision,
    plan: data.plan,
    plan_explanation: data.plan_explanation,
    plan_done: data.plan_done,
    plan_total: data.plan_total,
    plan_truncated: data.plan_truncated,
    current_stage: data.current_stage,
    stages_seen: data.stages_seen,
    activity_stats: data.activity_stats,
    token_usage: data.token_usage,
    token_usage_scope: data.token_usage_scope,
    duration_ms: data.duration_ms || 0,
    elapsed_ms: data.elapsed_ms,
  };
  const hasRichProgress = Boolean(
    status === "RUNNING" || (data.plan_total && data.plan_total > 0) || (data.plan && data.plan.length > 0),
  );
  const stepsHtml = hasRichProgress
    ? `${renderCallProgressBlock(cardProgressRec, {
        isRunning: status === "RUNNING",
        tone: "var(--fg-accent)",
        planExpanded,
        compact: status !== "RUNNING",
      })}${
        status === "RUNNING" && data.steps?.length
          ? renderCallStepsBlock(cardProgressRec, {
              isRunning: true,
              tone: "var(--fg-accent)",
              defaultVisible: 4,
              allowToggle: false,
            })
          : ""
      }`
    : "";
  const tokenScopeBadge = formatTokenScopeLabel(data.token_usage_scope);
  const body = `
    ${stepsHtml}
    ${
      usage
        ? `<div class="vial-row">
      ${renderTokenVial(usage, data.engine)}
      <span class="mono tabular vial-total">${formatTokens(usage.total_tokens)}</span>
      ${tokenScopeBadge ? `<span class="pill">${escapeHtml(tokenScopeBadge)}</span>` : ""}
      <span class="pill">${escapeHtml(t("cacheHitShort", { rate: cacheHitRate(usage, data.engine).toFixed(0) }))}</span>
    </div>`
        : ""
    }
    ${renderFileChips(data.changed_files, data.changed_files_total)}
    ${data.error ? `<div class="err-box">${escapeHtml(data.error)}</div>` : ""}
    ${renderDetails(data, output)}`;
  renderCard(data, status, body, status === "RUNNING" ? `<span id="live-elapsed">${elapsed}</span>` : elapsed);
  if (status === "RUNNING") startTimer(data.elapsed_ms || 0);
}

function rerenderState(): void {
  if (state.kind === "loading") {
    const elapsed = performance.now() - elapsedOrigin;
    renderLoading(state.args);
    startTimer(elapsed);
  } else if (state.kind === "result") {
    renderResult(state.raw);
  } else if (state.kind === "cancelled") {
    renderCard({}, "CANCELLED", state.reason ? `<div class="err-box">${escapeHtml(state.reason)}</div>` : "", "");
  }
}

const app = new App({ name: "AGY-Codex Card", version: APP_VERSION }, {});

root.addEventListener("toggle", (event) => {
  const target = event.target as HTMLDetailsElement;
  if (target.id === "card-details") detailsOpen = target.open;
}, true);

root.addEventListener("click", (event) => {
  const button = (event.target as HTMLElement).closest("button");
  if (!button) return;
  if (button.hasAttribute("data-toggle-lang")) {
    toggleLang();
    return;
  }
  if (button.dataset.togglePlanExpand) {
    planExpanded = !planExpanded;
    rerenderState();
    return;
  }
  if (button.dataset.file) void openFileInAuxPane(app, resultCwd, button.dataset.file);
  if (button.id === "copy-thread") void copyWithFeedback(resultThreadId, "Thread ID");
  if (button.id === "copy-summary") void copyWithFeedback(lastOutputText, t("tabSummary"));
  if (button.getAttribute("role") === "tab") {
    activeTabIndex = Number(button.dataset.tabIdx || 0);
    root.querySelectorAll<HTMLButtonElement>('[role="tab"]').forEach((tab, idx) => {
      const selected = idx === activeTabIndex;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      const panel = document.getElementById(`detail-${idx}`);
      if (panel) panel.hidden = !selected;
    });
  }
});

onLangChange(() => rerenderState());

app.ontoolinput = ({ arguments: args }) => renderLoading(args || {});
app.ontoolresult = renderResult;
app.ontoolcancelled = ({ reason }) => {
  state = { kind: "cancelled", reason };
  window.clearInterval(activeTimer);
  renderCard({}, "CANCELLED", reason ? `<div class="err-box">${escapeHtml(reason)}</div>` : "", "");
};
bindThemeLifecycle(app);
installFloatingTooltips();

await app.connect();
applyThemeFromContext(app.getHostContext());
