/**
 * Shared human-readable execution progress, plan checklist, phase rail,
 * and structured step timeline renderer for Sidebar, Dashboard, and Inline Card.
 */

import { ICONS, stepKindIcon } from "./icons.js";
import { getLang, t, type MessageKey } from "./i18n.js";
import {
  escapeHtml,
  formatClockTime,
  formatDuration,
  formatTokens,
  type ActivityStats,
  type CallStep,
  type CodexCallPayload,
  type PlanStep,
  type TelemetryRecord,
} from "./shared.js";

export type ProgressRecordLike = Pick<
  TelemetryRecord,
  | "call_id"
  | "tool"
  | "status"
  | "sandbox"
  | "cwd"
  | "prompt_preview"
  | "progress_note"
  | "steps"
  | "step_count"
  | "progress_revision"
  | "plan"
  | "plan_explanation"
  | "plan_done"
  | "plan_total"
  | "plan_truncated"
  | "current_stage"
  | "stages_seen"
  | "activity_stats"
  | "token_usage"
  | "token_usage_scope"
  | "profile_id"
  | "review_round"
  | "execution_track"
  | "duration_ms"
  | "elapsed_ms"
>;

export const PROGRESS_UI_CSS = `
.prog-wrap { display: grid; gap: 7px; min-width: 0; }
.prog-head {
  display: flex; align-items: center; justify-content: space-between;
  gap: 8px; flex-wrap: wrap; min-width: 0;
}
.prog-title {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold);
  color: var(--fg-text-2); min-width: 0;
}
.prog-num {
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold);
  color: var(--fg-muted); white-space: nowrap; flex: none;
}
.prog-num.is-done { color: var(--fg-ok); }
.prog-num.is-failed { color: var(--fg-err); }
.prog-num.is-waiting { color: var(--fg-warn); }
.prog-num.is-handback { color: var(--fg-info); }

/* Real plan segmented progress bar */
.prog-plan-bar {
  display: flex; align-items: center; gap: 3px; height: 6px; width: 100%;
}
.prog-plan-bar-ratio {
  position: relative; height: 6px; width: 100%; border-radius: 999px;
  background: var(--fg-surface-3, rgba(128,128,128,0.16)); overflow: hidden;
}
.prog-plan-bar-ratio-fill {
  height: 100%; border-radius: 999px; background: var(--fg-ok); opacity: 0.9;
  transition: width 260ms cubic-bezier(.22,1,.36,1);
}
.prog-plan-bar-ratio-fill.is-running {
  background: linear-gradient(90deg, var(--fg-ok), var(--fg-accent));
}
.prog-plan-bar-ratio-fill.is-failed { background: var(--fg-err); opacity: 0.82; }
.prog-plan-seg {
  flex: 1; height: 100%; border-radius: 999px;
  background: var(--fg-surface-3, rgba(128,128,128,0.16));
  transition: background 240ms ease, opacity 240ms ease;
  min-width: 4px;
}
.prog-plan-seg.is-done { background: var(--fg-ok); opacity: 0.9; }
.prog-plan-seg.is-active {
  background: linear-gradient(90deg, var(--fg-accent), color-mix(in srgb, var(--fg-accent) 55%, #fff), var(--fg-accent));
  background-size: 220% 100%;
  animation: prog-sheen 1.8s linear infinite;
}
.prog-plan-seg.is-failed { background: var(--fg-err); opacity: 0.82; }

/* Honest indeterminate / terminal stage progress bar (when no plan exists) */
.prog-rail-track {
  position: relative; height: 5px; width: 100%; border-radius: 999px;
  background: var(--fg-surface-3, rgba(128,128,128,0.14)); overflow: hidden;
}
.prog-rail-fill {
  height: 100%; border-radius: 999px;
  transition: width 260ms cubic-bezier(.22,1,.36,1), background 200ms ease;
}
.prog-rail-fill.is-running {
  position: absolute; top: 0; bottom: 0; width: 42%;
  background: linear-gradient(90deg, transparent, var(--prog-tone, var(--fg-accent)) 35%, color-mix(in srgb, var(--prog-tone, var(--fg-accent)) 60%, #fff) 65%, transparent);
  animation: prog-travel 1.75s cubic-bezier(.4,0,.2,1) infinite;
}
.prog-rail-fill.is-done { width: 100%; background: var(--fg-ok); opacity: 0.88; }
.prog-rail-fill.is-failed { width: 100%; background: var(--fg-err); opacity: 0.78; }
.prog-rail-fill.is-handback { width: 100%; background: var(--fg-info); opacity: 0.82; }
.prog-rail-fill.is-waiting { width: 100%; background: var(--fg-warn); opacity: 0.82; }
@keyframes prog-travel {
  0% { transform: translateX(-110%); }
  100% { transform: translateX(260%); }
}
@keyframes prog-sheen {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

/* Stage milestone pills (honest non-percentage progress) */
.prog-stages {
  display: flex; align-items: center; gap: 4px; flex-wrap: wrap;
}
.prog-stage-pill {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 7px; border-radius: 999px;
  font-size: 11px; line-height: 1.3; font-weight: var(--fg-w-medium);
  color: var(--fg-subtle); background: var(--fg-surface-2);
  border: 1px solid transparent;
  transition: background 180ms ease, color 180ms ease, border-color 180ms ease;
}
.prog-stage-pill.is-done {
  color: var(--fg-ok);
  background: color-mix(in srgb, var(--fg-ok) 10%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 24%, transparent);
}
.prog-stage-pill.is-active {
  color: var(--fg-accent);
  background: color-mix(in srgb, var(--fg-accent) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 32%, transparent);
  font-weight: var(--fg-w-semibold);
}
.prog-stage-dot {
  width: 5px; height: 5px; border-radius: 50%; background: currentColor; flex: none;
}
.prog-stage-pill.is-active .prog-stage-dot { animation: prog-pulse 1.4s ease-in-out infinite; }
.prog-stage-sep { color: var(--fg-border-strong); font-size: 10px; user-select: none; }
@keyframes prog-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.35; } }

/* Collapsible real plan checklist */
.prog-plan-box {
  display: grid; gap: 4px; padding: 7px 9px; border-radius: 8px;
  background: var(--fg-surface-2);
  border: 1px solid color-mix(in srgb, var(--fg-border) 88%, transparent);
  min-width: 0;
}
.prog-plan-note {
  font-size: 11px; line-height: 1.4; color: var(--fg-muted);
  padding-bottom: 2px; border-bottom: 1px dashed var(--fg-border);
  overflow-wrap: anywhere;
}
.prog-plan-list { display: grid; gap: 3px; min-width: 0; }
.prog-plan-item {
  display: flex; align-items: flex-start; gap: 6px; min-width: 0;
  font-size: var(--fg-fs-xs); line-height: 1.42; color: var(--fg-muted);
}
.prog-plan-item.is-done { color: var(--fg-subtle); }
.prog-plan-item.is-done .prog-plan-text { text-decoration: line-through; text-decoration-color: color-mix(in srgb, var(--fg-subtle) 50%, transparent); }
.prog-plan-item.is-active { color: var(--fg-text); font-weight: var(--fg-w-semibold); }
.prog-plan-ico {
  width: 14px; height: 14px; flex: none; display: grid; place-items: center; margin-top: 1px;
}
.prog-plan-ico.is-done { color: var(--fg-ok); }
.prog-plan-ico.is-active { color: var(--fg-accent); }
.prog-plan-ico.is-pending { color: var(--fg-subtle); opacity: 0.65; }
.prog-plan-ring {
  width: 8px; height: 8px; border-radius: 50%; border: 1.5px solid currentColor; display: block;
}
.prog-plan-live-dot {
  width: 7px; height: 7px; border-radius: 50%; background: currentColor; display: block;
  box-shadow: 0 0 0 3px color-mix(in srgb, currentColor 22%, transparent);
  animation: prog-pulse 1.4s ease-in-out infinite;
}
.prog-plan-text { flex: 1; min-width: 0; overflow-wrap: anywhere; word-break: break-word; }

/* Activity stats chips */
.prog-stats-row {
  display: flex; align-items: center; flex-wrap: wrap; gap: 4px;
}
.prog-stat-chip {
  display: inline-flex; align-items: center; gap: 3px;
  padding: 1px 6px; border-radius: 6px;
  font-size: 11px; line-height: 1.35; font-weight: var(--fg-w-medium);
  color: var(--fg-muted); background: var(--fg-surface-2);
  border: 1px solid color-mix(in srgb, var(--fg-border) 75%, transparent);
  white-space: nowrap;
}
.prog-stat-chip.is-read { color: var(--fg-info); background: color-mix(in srgb, var(--fg-info) 9%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-info) 22%, transparent); }
.prog-stat-chip.is-edit { color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 9%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-ok) 22%, transparent); }
.prog-stat-chip.is-cmd { color: var(--fg-warn); background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-warn) 24%, transparent); }
.prog-stat-chip.is-mcp { color: var(--fg-accent); background: color-mix(in srgb, var(--fg-accent) 10%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-accent) 24%, transparent); }
.prog-stat-chip.is-err { color: var(--fg-err); background: color-mix(in srgb, var(--fg-err) 10%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-err) 24%, transparent); }

/* Rich action step timeline (vertical connected nodes) */
.prog-sec-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  margin-bottom: 3px; min-width: 0;
}
.prog-sec-label {
  display: inline-flex; align-items: center; gap: 5px;
  margin: 0; font-size: 12px; font-weight: 650; line-height: 18px;
  color: var(--fg-text); flex: none;
}
.prog-sec-label svg {
  color: var(--sb-brand, var(--fg-accent));
  width: 13.5px; height: 13.5px; flex: none;
}
.prog-sec-count {
  font-size: 10.5px; font-weight: var(--fg-w-semibold);
  border-radius: 5px; padding: 0 5px; line-height: 16px;
  background: linear-gradient(115deg, color-mix(in srgb, var(--sb-blue, #2563eb) 11%, var(--fg-surface)), color-mix(in srgb, var(--sb-violet, #7c3aed) 12%, var(--fg-surface)));
  border: 1px solid color-mix(in srgb, var(--sb-brand, #4f46e5) 18%, transparent);
  color: var(--sb-brand, #4f46e5);
}
.prog-sec-stats {
  font-size: 10.5px; font-weight: var(--fg-w-medium); color: var(--fg-subtle);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0;
}
.prog-step-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0; }
.prog-step-item {
  position: relative;
  display: flex; align-items: flex-start; gap: 8px; min-width: 0;
  padding: 4.5px 4px; border-radius: 7px;
  font-size: 12px; line-height: 17px; color: var(--fg-text);
  transition: background 150ms ease, color 150ms ease;
}
.prog-step-item:not(:last-child)::after {
  content: "";
  position: absolute;
  left: 12px;
  top: 22px;
  bottom: -4px;
  width: 1px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--sb-blue, #2563eb) 28%, var(--fg-border)), color-mix(in srgb, var(--sb-violet, #7c3aed) 22%, var(--fg-border)));
}
.prog-step-item.is-active {
  background: linear-gradient(105deg, color-mix(in srgb, var(--sb-blue, #2563eb) 8%, var(--fg-surface-2)), color-mix(in srgb, var(--sb-violet, #7c3aed) 6%, var(--fg-surface-2)));
  color: var(--fg-text);
  font-weight: var(--fg-w-medium);
}
.prog-step-item.is-failed {
  background: color-mix(in srgb, var(--fg-err) 7%, var(--fg-surface));
  color: var(--fg-text);
}
.prog-step-icon {
  position: relative; z-index: 1;
  width: 17px; height: 17px; flex: none; border-radius: 50%;
  display: grid; place-items: center; margin-top: 0.5px;
  background: color-mix(in srgb, currentColor 12%, var(--fg-surface));
}
.prog-step-icon svg { width: 10.5px; height: 10.5px; stroke-width: 2.1; }
.prog-step-icon.is-pulse {
  animation: prog-radiate 1.9s ease-out infinite;
}
@keyframes prog-radiate {
  0% { box-shadow: 0 0 0 0 color-mix(in srgb, currentColor 32%, transparent); }
  100% { box-shadow: 0 0 0 6px transparent; }
}
.prog-step-body {
  flex: 1; min-width: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 3px 5px;
}
.prog-step-list.is-compact-rows .prog-step-body {
  flex-wrap: nowrap; align-items: center; gap: 6px;
}
.prog-step-list.is-compact-rows .prog-step-verb {
  padding: 0; border-radius: 0; background: transparent;
  font-size: 11.5px; font-weight: var(--fg-w-semibold); line-height: 1.4;
  color: var(--fg-muted);
}
.prog-step-list.is-compact-rows .prog-step-verb.tone-read { color: color-mix(in srgb, var(--sb-blue, #2563eb) 84%, var(--fg-muted)); }
.prog-step-list.is-compact-rows .prog-step-verb.tone-edit { color: color-mix(in srgb, var(--sb-emerald, #10b981) 82%, var(--fg-muted)); }
.prog-step-list.is-compact-rows .prog-step-verb.tone-cmd { color: color-mix(in srgb, var(--fg-warn) 84%, var(--fg-muted)); }
.prog-step-list.is-compact-rows .prog-step-verb.tone-tool { color: color-mix(in srgb, var(--sb-violet, #7c3aed) 84%, var(--fg-muted)); }
.prog-step-list.is-compact-rows .prog-step-verb.tone-think { color: color-mix(in srgb, var(--sb-brand, #4f46e5) 84%, var(--fg-muted)); }
.prog-step-list.is-compact-rows .prog-step-verb.tone-err { color: var(--fg-err); }
.prog-step-list.is-compact-rows .prog-step-item.is-active .prog-step-verb { color: var(--sb-brand, #4f46e5); }
.prog-step-list.is-compact-rows .prog-step-target {
  display: block; flex: 1 1 auto;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  -webkit-line-clamp: unset;
}
.prog-step-verb {
  flex: none; font-size: 10.5px; font-weight: var(--fg-w-semibold);
  padding: 0 5px; border-radius: 4px; line-height: 1.5;
  color: var(--fg-text-2); background: var(--fg-surface-3, rgba(128,128,128,0.13));
}
.prog-step-verb.tone-read { color: var(--fg-info); background: color-mix(in srgb, var(--fg-info) 11%, transparent); }
.prog-step-verb.tone-edit { color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 11%, transparent); }
.prog-step-verb.tone-cmd { color: var(--fg-warn); background: color-mix(in srgb, var(--fg-warn) 13%, transparent); }
.prog-step-verb.tone-tool { color: var(--fg-accent); background: color-mix(in srgb, var(--fg-accent) 12%, transparent); }
.prog-step-verb.tone-think { color: #7c3aed; background: color-mix(in srgb, #7c3aed 11%, transparent); }
.prog-step-verb.tone-err { color: var(--fg-err); background: color-mix(in srgb, var(--fg-err) 12%, transparent); }

.prog-step-target {
  flex: 1 1 120px; min-width: 0;
  color: inherit;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; overflow-wrap: anywhere; word-break: break-word;
}
.prog-step-target.is-mono { font-family: var(--fg-font-mono, var(--fg-mono)); font-size: 11.5px; }
.prog-step-badge {
  flex: none; font-size: 10px; padding: 0 4px; border-radius: 4px;
  font-family: var(--fg-font-mono, var(--fg-mono)); white-space: nowrap;
}
.prog-step-badge.is-diff { color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 10%, transparent); }
.prog-step-badge.is-err { color: var(--fg-err); background: color-mix(in srgb, var(--fg-err) 12%, transparent); }
.prog-step-badge.is-interrupted { color: var(--fg-muted); background: color-mix(in srgb, var(--fg-muted) 12%, transparent); }
.prog-step-meta {
  flex: none; display: inline-flex; align-items: center; gap: 4px;
  white-space: nowrap; font-size: 11px; color: var(--fg-subtle); margin-top: 1px;
}
.prog-step-dur { color: var(--fg-muted); font-size: 10.5px; }

.prog-expand-btn {
  justify-self: start; background: none; border: none; padding: 3px 5px; margin-top: 2px;
  font-size: 11px; font-weight: var(--fg-w-medium); color: var(--sb-brand, var(--fg-accent));
  cursor: pointer; border-radius: 5px;
}
.prog-expand-btn:hover { background: color-mix(in srgb, var(--sb-brand, var(--fg-accent)) 10%, transparent); }

.prog-role-chip {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: var(--fg-w-semibold);
  color: var(--sb-brand, #4f46e5);
  background: linear-gradient(115deg, color-mix(in srgb, var(--sb-blue, #2563eb) 10%, var(--fg-surface)), color-mix(in srgb, var(--sb-violet, #7c3aed) 11%, var(--fg-surface)));
  border: 1px solid color-mix(in srgb, var(--sb-brand, #4f46e5) 26%, transparent);
  white-space: nowrap;
}
.prog-role-chip.is-review {
  color: var(--sb-violet, #7c3aed);
  background: color-mix(in srgb, var(--sb-violet, #7c3aed) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--sb-violet, #7c3aed) 28%, transparent);
}
.prog-role-chip.is-exec {
  color: var(--sb-blue, #2563eb);
  background: color-mix(in srgb, var(--sb-blue, #2563eb) 10%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--sb-blue, #2563eb) 26%, transparent);
}
`;

type VerbTone = "read" | "edit" | "cmd" | "tool" | "think" | "err" | "neutral";

interface ActionMeta {
  verbKey: MessageKey;
  tone: VerbTone;
  monoTarget?: boolean;
}

const ACTION_META: Record<string, ActionMeta> = {
  read_file: { verbKey: "stepActReadFile", tone: "read", monoTarget: true },
  list_files: { verbKey: "stepActListFiles", tone: "read", monoTarget: true },
  search_code: { verbKey: "stepActSearchCode", tone: "read", monoTarget: true },
  run_tests: { verbKey: "stepActRunTests", tone: "cmd", monoTarget: true },
  run_build: { verbKey: "stepActRunBuild", tone: "cmd", monoTarget: true },
  git_op: { verbKey: "stepActGitOp", tone: "cmd", monoTarget: true },
  run_command: { verbKey: "stepActRunCmd", tone: "cmd", monoTarget: true },
  edit_file: { verbKey: "stepActEditFile", tone: "edit", monoTarget: true },
  create_file: { verbKey: "stepActCreateFile", tone: "edit", monoTarget: true },
  delete_file: { verbKey: "stepActDeleteFile", tone: "err", monoTarget: true },
  mcp_tool: { verbKey: "stepActMcpTool", tone: "tool", monoTarget: true },
  dynamic_tool: { verbKey: "stepActDynTool", tone: "tool", monoTarget: true },
  subagent: { verbKey: "stepActSubagent", tone: "tool" },
  web_search: { verbKey: "stepActWebSearch", tone: "read" },
  view_image: { verbKey: "stepActViewImage", tone: "read", monoTarget: true },
  reasoning: { verbKey: "stepActReasoning", tone: "think" },
  plan: { verbKey: "stepActPlan", tone: "think" },
  commentary: { verbKey: "stepActCommentary", tone: "neutral" },
  final_answer: { verbKey: "stepActFinalAnswer", tone: "edit" },
  review_mode: { verbKey: "stepActReviewMode", tone: "think" },
  compact: { verbKey: "stepActCompact", tone: "neutral" },
};

const LEGACY_TEMPLATE_RE = /^(Started|Completed)\s+(command execution|file changes|reasoning|agent message|MCP tool call|dynamic tool call|web search|plan)$/i;

const LEGACY_KIND_TO_ACTION: Record<string, string> = {
  "command execution": "run_command",
  "file changes": "edit_file",
  reasoning: "reasoning",
  "agent message": "commentary",
  "mcp tool call": "mcp_tool",
  "dynamic tool call": "dynamic_tool",
  "web search": "web_search",
  plan: "plan",
};

const REVIEW_PREFIX_RE = /^\[Review\s+round\s+\d+(?:\/\d+)?(?:\s*\|\s*[^\]|]+)*\]\s*/i;

export interface FormattedStepDisplay {
  verb: string;
  tone: VerbTone;
  target: string;
  monoTarget: boolean;
  tooltip: string;
  status: "in_progress" | "completed" | "failed" | "declined";
  diffBadge: string;
  exitBadge: string;
  durationText: string;
}

export function formatStepDisplay(step: CallStep, isLatestActive = false): FormattedStepDisplay {
  const rawLabel = String(step.label || "").trim();
  const rawAction = String(step.action || "").trim();
  const rawStatus = String(step.status || "").trim().toLowerCase();

  let status: "in_progress" | "completed" | "failed" | "declined" =
    rawStatus === "failed"
      ? "failed"
      : rawStatus === "declined"
        ? "declined"
        : rawStatus === "in_progress"
          ? "in_progress"
          : rawStatus === "completed"
            ? "completed"
            : isLatestActive
              ? "in_progress"
              : "completed";

  let action = rawAction;
  let target = typeof step.target === "string" ? step.target.trim() : "";

  // Graceful localization of legacy system-generated "Started/Completed <item>" labels only.
  // Never mangle or translate free-form text emitted by Codex itself.
  if (!action) {
    const legacyMatch = rawLabel.match(LEGACY_TEMPLATE_RE);
    if (legacyMatch) {
      const stateWord = legacyMatch[1].toLowerCase();
      const itemWord = legacyMatch[2].toLowerCase();
      action = LEGACY_KIND_TO_ACTION[itemWord] || "";
      if (!rawStatus) {
        status = stateWord === "started" ? (isLatestActive ? "in_progress" : "completed") : "completed";
      }
      target = "";
    } else {
      switch (step.kind) {
        case "commandExecution":
          action = "run_command";
          break;
        case "fileChange":
          action = "edit_file";
          break;
        case "mcpToolCall":
          action = "mcp_tool";
          break;
        case "dynamicToolCall":
          action = "dynamic_tool";
          break;
        case "webSearch":
          action = "web_search";
          break;
        case "reasoning":
          action = "reasoning";
          break;
        case "plan":
          action = "plan";
          break;
        case "agentMessage":
          action = "commentary";
          break;
        default:
          action = "other";
      }
      target = rawLabel;
    }
  }

  const meta: ActionMeta = ACTION_META[action] || { verbKey: "stepActOther", tone: "neutral" };
  let verb = t(meta.verbKey);
  if (action === "reasoning" && !target) {
    target = status === "in_progress" ? t("stepReasoningActive") : t("stepReasoningDone");
  } else if (!target) {
    if (status === "in_progress") {
      target = t("stepStatusRunning");
    } else if (status === "failed") {
      target = t("stepStatusFailed");
    } else if (status === "declined") {
      target = t("stepStatusDeclined");
    } else {
      target = t("stepStatusDone");
    }
  }

  // Append "+N files" when a multi-file patch touches >1 file
  if (
    (action === "edit_file" || action === "create_file" || action === "delete_file") &&
    typeof step.files_count === "number" &&
    step.files_count > 1 &&
    !target.includes(`+${step.files_count - 1}`)
  ) {
    target = `${target} (+${step.files_count - 1})`;
  }

  let diffBadge = "";
  const added = typeof step.lines_added === "number" ? step.lines_added : 0;
  const removed = typeof step.lines_removed === "number" ? step.lines_removed : 0;
  if (added > 0 || removed > 0) {
    diffBadge = `${added > 0 ? `+${added}` : ""}${added > 0 && removed > 0 ? " " : ""}${removed > 0 ? `-${removed}` : ""}`;
  }

  let exitBadge = "";
  if (status === "failed" && typeof step.exit_code === "number" && step.exit_code !== 0) {
    exitBadge = `exit ${step.exit_code}`;
  } else if (status === "declined") {
    exitBadge = t("stepStatusDeclined");
  }

  const durationText =
    typeof step.duration_ms === "number" && step.duration_ms >= 100
      ? formatDuration(step.duration_ms)
      : "";

  const detail = typeof step.detail === "string" ? step.detail.trim() : "";
  const tooltipParts = [
    `${verb}${target ? `: ${target}` : ""}`,
    detail && detail !== target ? detail : "",
    durationText ? `(${durationText})` : "",
  ].filter(Boolean);
  const tooltip = tooltipParts.join("\n") || rawLabel;

  return {
    verb,
    tone: status === "failed" ? "err" : meta.tone,
    target,
    monoTarget: Boolean(meta.monoTarget && target && target !== t("stepStatusRunning") && target !== t("stepStatusDone")),
    tooltip,
    status,
    diffBadge,
    exitBadge,
    durationText,
  };
}

export function formatStepCompactText(step: CallStep): string {
  const d = formatStepDisplay(step, false);
  const base = d.target ? `${d.verb} · ${d.target}` : d.verb;
  return base.length > 76 ? `${base.slice(0, 75)}…` : base;
}

export function formatDisplayPrompt(rec: Pick<ProgressRecordLike, "tool" | "prompt_preview" | "progress_note" | "cwd">): {
  text: string;
  tooltip: string;
} {
  const raw = String(rec.prompt_preview || "").trim();
  if (!raw) {
    const fallback = String(rec.progress_note || rec.cwd || "").trim();
    return { text: fallback, tooltip: fallback };
  }
  if (rec.tool === "codex_review" && REVIEW_PREFIX_RE.test(raw)) {
    const stripped = raw.replace(REVIEW_PREFIX_RE, "").trim();
    return { text: stripped || raw, tooltip: raw };
  }
  return { text: raw, tooltip: raw };
}

export function renderTaskRoleChip(rec: Pick<ProgressRecordLike, "tool" | "review_round" | "execution_track">): string {
  const tool = String(rec.tool || "").trim();
  if (!tool) return "";
  if (tool === "codex_review") {
    const label =
      typeof rec.review_round === "number" && rec.review_round > 0
        ? t("taskRoleReviewRound", { n: rec.review_round })
        : t("taskRoleReview");
    return `<span class="prog-role-chip is-review">${escapeHtml(label)}</span>`;
  }
  if (tool === "codex_ask") {
    return `<span class="prog-role-chip">${escapeHtml(t("taskRoleAsk"))}</span>`;
  }
  if (tool === "codex_start_task") {
    const label = rec.execution_track === "wave" ? t("taskRoleWave") : t("taskRoleBgTask");
    return `<span class="prog-role-chip is-exec">${escapeHtml(label)}</span>`;
  }
  if (tool === "codex_run_task") {
    const label = rec.execution_track === "wave" ? t("taskRoleWave") : t("taskRoleTask");
    return `<span class="prog-role-chip is-exec">${escapeHtml(label)}</span>`;
  }
  if (tool === "codex_generate_image") {
    return `<span class="prog-role-chip">${escapeHtml(t("taskRoleImage"))}</span>`;
  }
  return "";
}

function isReadOnlyRecord(rec: Pick<ProgressRecordLike, "tool" | "sandbox">): boolean {
  const sb = String(rec.sandbox || "").toLowerCase();
  if (sb.includes("read")) return true;
  return rec.tool === "codex_ask" || rec.tool === "codex_review";
}

function stageLabel(stage: string): string {
  switch (stage) {
    case "preparing":
      return t("progStagePreparing");
    case "exploring":
      return t("progStageExploring");
    case "editing":
      return t("progStageEditing");
    case "verifying":
      return t("progStageVerifying");
    case "responding":
      return t("progStageResponding");
    default:
      return stage;
  }
}

export function formatTokenScopeLabel(scope?: string | null): string {
  if (scope === "last") return t("progTokenScopeLast");
  if (scope === "thread") return t("progTokenScopeThread");
  return "";
}

export function formatTokensWithScope(
  usage?: { total_tokens: number } | null,
  scope?: string | null,
): string {
  if (!usage || !(usage.total_tokens > 0)) return "";
  const hint = formatTokenScopeLabel(scope);
  return `${formatTokens(usage.total_tokens)} tok${hint ? ` (${hint})` : ""}`;
}

export function resolveHonestActionCount(rec: Pick<ProgressRecordLike, "activity_stats" | "step_count" | "steps">): number {
  if (rec.activity_stats && typeof rec.activity_stats.total_actions === "number") {
    return Math.max(0, rec.activity_stats.total_actions);
  }
  if (typeof rec.step_count === "number" && rec.step_count >= 0) {
    return rec.step_count;
  }
  return rec.steps?.length || 0;
}

export function formatInlineActivitySummary(stats: ActivityStats | null | undefined): string {
  if (!stats) return "";
  const parts: string[] = [];
  if (stats.reads > 0) parts.push(t("progStatReads", { n: stats.reads }));
  if (stats.searches > 0) parts.push(t("progStatSearches", { n: stats.searches }));
  if (stats.files_touched > 0 || stats.edits > 0) {
    parts.push(t("progStatEdits", { n: stats.files_touched > 0 ? stats.files_touched : stats.edits }));
  }
  if (stats.commands > 0) parts.push(t("progStatCommands", { n: stats.commands }));
  if (stats.mcp_tools > 0) parts.push(t("progStatMcp", { n: stats.mcp_tools }));
  if (stats.web_searches > 0) parts.push(t("progStatWeb", { n: stats.web_searches }));
  if (stats.failed_actions > 0) parts.push(t("progStatFailed", { n: stats.failed_actions }));
  return parts.join(" · ");
}

function renderActivityStatsRow(
  stats: ActivityStats | null | undefined,
  rec: Pick<ProgressRecordLike, "token_usage" | "token_usage_scope">,
  showTokensInline = false,
): string {
  const chips: string[] = [];
  if (stats) {
    if (stats.reads > 0) {
      chips.push(`<span class="prog-stat-chip is-read">${escapeHtml(t("progStatReads", { n: stats.reads }))}</span>`);
    }
    if (stats.searches > 0) {
      chips.push(`<span class="prog-stat-chip is-read">${escapeHtml(t("progStatSearches", { n: stats.searches }))}</span>`);
    }
    if (stats.files_touched > 0 || stats.edits > 0) {
      const n = stats.files_touched > 0 ? stats.files_touched : stats.edits;
      chips.push(`<span class="prog-stat-chip is-edit">${escapeHtml(t("progStatEdits", { n }))}</span>`);
    }
    if (stats.commands > 0) {
      chips.push(`<span class="prog-stat-chip is-cmd">${escapeHtml(t("progStatCommands", { n: stats.commands }))}</span>`);
    }
    if (stats.mcp_tools > 0) {
      chips.push(`<span class="prog-stat-chip is-mcp">${escapeHtml(t("progStatMcp", { n: stats.mcp_tools }))}</span>`);
    }
    if (stats.web_searches > 0) {
      chips.push(`<span class="prog-stat-chip is-read">${escapeHtml(t("progStatWeb", { n: stats.web_searches }))}</span>`);
    }
    if (stats.failed_actions > 0) {
      chips.push(`<span class="prog-stat-chip is-err">${escapeHtml(t("progStatFailed", { n: stats.failed_actions }))}</span>`);
    }
  }
  if (showTokensInline) {
    const tokLabel = formatTokensWithScope(rec.token_usage, rec.token_usage_scope);
    if (tokLabel) {
      chips.push(`<span class="prog-stat-chip mono tabular">${escapeHtml(tokLabel)}</span>`);
    }
  }
  return chips.length ? `<div class="prog-stats-row">${chips.join("")}</div>` : "";
}

export interface ProgressRenderOptions {
  isRunning: boolean;
  tone: string;
  planExpanded: boolean;
  compact?: boolean;
  showTokensInline?: boolean;
}

export function renderCallProgressBlock(rec: ProgressRecordLike, opts: ProgressRenderOptions): string {
  const { isRunning, tone, planExpanded, compact = false, showTokensInline = false } = opts;
  const plan: PlanStep[] = Array.isArray(rec.plan) ? rec.plan : [];
  const planTotal = typeof rec.plan_total === "number" && rec.plan_total > 0 ? rec.plan_total : plan.length;
  const planDone =
    typeof rec.plan_done === "number" && rec.plan_done >= 0
      ? Math.min(planTotal, rec.plan_done)
      : plan.filter((p) => p.status === "completed").length;

  const isDone = !isRunning && rec.status === "completed";
  const isHandback = !isRunning && rec.status === "handed_back";
  const isWaiting = !isRunning && rec.status === "waiting_reset";
  const isFailed = !isRunning && !isDone && !isHandback && !isWaiting;

  const numCls = isDone ? "is-done" : isFailed ? "is-failed" : isWaiting ? "is-waiting" : isHandback ? "is-handback" : "";
  const statsHtml = renderActivityStatsRow(rec.activity_stats, rec, showTokensInline);

  // Mode 1: Real plan-driven progress from turn/plan/updated
  if (planTotal > 0) {
    const pct = Math.round((100 * planDone) / planTotal);
    const isTruncated = Boolean(rec.plan_truncated || planTotal > plan.length);

    let barHtml: string;
    if (isTruncated || plan.length === 0) {
      const fillCls = isFailed ? "is-failed" : isRunning ? "is-running" : "";
      barHtml = `<div class="prog-plan-bar-ratio" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><div class="prog-plan-bar-ratio-fill ${fillCls}" style="width:${pct}%;"></div></div>`;
    } else {
      const segHtml = plan
        .map((item) => {
          const cls =
            item.status === "completed"
              ? "is-done"
              : item.status === "in_progress"
                ? isRunning
                  ? "is-active"
                  : isFailed
                    ? "is-failed"
                    : ""
                : "";
          return `<span class="prog-plan-seg ${cls}" title="${escapeHtml(item.step || "")}"></span>`;
        })
        .join("");
      barHtml = `<div class="prog-plan-bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100">${segHtml}</div>`;
    }

    // Determine visible plan items (show all if <= 4 or expanded; otherwise focus window around active step)
    let checklistHtml = "";
    if (plan.length > 0 && !compact) {
      const defaultLimit = 4;
      const needsToggle = plan.length > defaultLimit;
      let visibleItems: { item: PlanStep; idx: number }[];
      if (planExpanded || !needsToggle) {
        visibleItems = plan.map((item, idx) => ({ item, idx }));
      } else {
        const activeIdx = plan.findIndex((p) => p.status === "in_progress");
        const focus = activeIdx >= 0 ? activeIdx : Math.max(0, plan.findIndex((p) => p.status === "pending"));
        const start = Math.max(0, Math.min(plan.length - defaultLimit, focus - 1));
        visibleItems = plan.slice(start, start + defaultLimit).map((item, offset) => ({ item, idx: start + offset }));
      }

      const itemsHtml = visibleItems
        .map(({ item }) => {
          const isItemDone = item.status === "completed";
          const isItemActive = item.status === "in_progress" && isRunning;
          const icoCls = isItemDone ? "is-done" : isItemActive ? "is-active" : "is-pending";
          const rowCls = isItemDone ? "is-done" : isItemActive ? "is-active" : "";
          const ico = isItemDone
            ? ICONS.check
            : isItemActive
              ? '<span class="prog-plan-live-dot"></span>'
              : '<span class="prog-plan-ring"></span>';
          return `<div class="prog-plan-item ${rowCls}">
            <span class="prog-plan-ico ${icoCls}">${ico}</span>
            <span class="prog-plan-text">${escapeHtml(item.step)}</span>
          </div>`;
        })
        .join("");

      const expandLabel = isTruncated
        ? t("progExpandPlanTruncated", { shown: plan.length, total: planTotal })
        : t("progExpandPlan", { n: planTotal });
      const toggleBtn = needsToggle
        ? `<button type="button" class="prog-expand-btn" data-toggle-plan-expand="${escapeHtml(rec.call_id)}">${escapeHtml(
            planExpanded ? t("progCollapsePlan") : expandLabel,
          )}</button>`
        : "";
      const noteHtml = rec.plan_explanation
        ? `<div class="prog-plan-note">${escapeHtml(rec.plan_explanation)}</div>`
        : "";
      checklistHtml = `<div class="prog-plan-box">${noteHtml}<div class="prog-plan-list">${itemsHtml}</div>${toggleBtn}</div>`;
    }

    const headTitle = isRunning
      ? t("progPlanLiveTitle")
      : isDone
        ? t("progPlanDoneTitle")
        : t("progPlanStoppedTitle");
    const numLabel = `${planDone}/${planTotal} · ${pct}%`;

    return `<div class="prog-wrap">
      <div class="prog-head">
        <span class="prog-title">${ICONS.list}<span>${escapeHtml(headTitle)}</span></span>
        <span class="prog-num mono tabular ${numCls}">${escapeHtml(numLabel)}</span>
      </div>
      ${barHtml}
      ${checklistHtml}
      ${statsHtml}
    </div>`;
  }

  // Mode 2: Honest phase rail + live activity stats (ZERO fake 11/12 percentages!)
  const readOnly = isReadOnlyRecord(rec);
  const pipeline = readOnly
    ? ["exploring", "verifying", "responding"]
    : ["exploring", "editing", "verifying", "responding"];
  const seen = new Set(Array.isArray(rec.stages_seen) ? rec.stages_seen : []);
  const current = rec.current_stage || (isRunning ? "preparing" : null);

  // Only mark stages that were genuinely observed in `stages_seen` (never fabricate skipped stages).
  const hasObservedStages = seen.size > 0 || Boolean(current);
  const stagePillsHtml = hasObservedStages
    ? pipeline
        .map((stage, idx) => {
          const isStageActive = isRunning && current === stage;
          const isStageDone = !isStageActive && seen.has(stage);
          const cls = isStageActive ? "is-active" : isStageDone ? "is-done" : "";
          const sep = idx > 0 ? '<span class="prog-stage-sep" aria-hidden="true">›</span>' : "";
          return `${sep}<span class="prog-stage-pill ${cls}"><span class="prog-stage-dot"></span><span>${escapeHtml(stageLabel(stage))}</span></span>`;
        })
        .join("")
    : "";

  const totalActions = resolveHonestActionCount(rec);
  const completedActions =
    typeof rec.activity_stats?.completed_actions === "number" ? rec.activity_stats.completed_actions : 0;

  const railCls = isRunning
    ? "is-running"
    : isDone
      ? "is-done"
      : isHandback
        ? "is-handback"
        : isWaiting
          ? "is-waiting"
          : "is-failed";

  let rightText = "";
  if (isRunning) {
    rightText = totalActions > 0 ? t("progActionsRunning", { n: totalActions }) : t("progStagePreparing");
  } else if (isDone) {
    rightText = totalActions > 0 ? t("progActionsDone", { n: totalActions }) : t("phaseCompleted");
  } else if (isHandback) {
    rightText = t("phaseHandedBack");
  } else if (isWaiting) {
    rightText = t("phaseWaitingReset");
  } else {
    rightText = completedActions > 0 ? t("progActionsStopped", { done: completedActions, total: Math.max(completedActions, totalActions) }) : t("phaseFailed");
  }

  const headLabel =
    isRunning && current ? stageLabel(current) : isDone ? t("progActivitySummary") : t("progLiveActivity");

  return `<div class="prog-wrap">
    <div class="prog-head">
      <span class="prog-title"><span>${escapeHtml(headLabel)}</span></span>
      <span class="prog-num mono tabular ${numCls}">${escapeHtml(rightText)}</span>
    </div>
    <div class="prog-rail-track"><div class="prog-rail-fill ${railCls}" style="--prog-tone:${tone};"></div></div>
    ${!compact && stagePillsHtml ? `<div class="prog-stages">${stagePillsHtml}</div>` : ""}
    ${statsHtml}
  </div>`;
}

export interface StepsRenderOptions {
  isRunning: boolean;
  tone: string;
  defaultVisible?: number;
  expanded?: boolean;
  allowToggle?: boolean;
  showHeader?: boolean;
  headerRightText?: string;
  order?: "desc" | "asc";
  compactRows?: boolean;
  useNativeTitle?: boolean;
}

export function compactDisplaySteps(steps: CallStep[], isRunning: boolean): CallStep[] {
  if (!steps.length) return [];
  const out: CallStep[] = [];
  for (let i = 0; i < steps.length; i++) {
    const step = steps[i];
    const isLast = i === steps.length - 1;
    const isLegacy = !step.action && !step.item_id;
    const rawLabel = String(step.label || "").trim();
    const legacyMatch = isLegacy ? rawLabel.match(LEGACY_TEMPLATE_RE) : null;

    // For legacy records (pre-structured telemetry), drop redundant "Started X" rows
    // when a subsequent step of the same kind already superseded them.
    if (legacyMatch && legacyMatch[1].toLowerCase() === "started" && !(isRunning && isLast)) {
      const next = steps[i + 1];
      if (next && next.kind === step.kind) {
        continue;
      }
      // Also drop bare "Started agent message" placeholders when not active
      if (step.kind === "agentMessage") {
        continue;
      }
    }

    // Collapse consecutive identical legacy placeholder rows (e.g. repeated empty reasoning).
    if (legacyMatch && out.length > 0 && !(isRunning && isLast)) {
      const prev = out[out.length - 1];
      if (!prev.action && !prev.item_id && prev.kind === step.kind && LEGACY_TEMPLATE_RE.test(String(prev.label || "").trim())) {
        out[out.length - 1] = step;
        continue;
      }
    }

    out.push(step);
  }
  return out;
}

export function renderCallStepsBlock(
  rec: Pick<ProgressRecordLike, "call_id" | "steps">,
  opts: StepsRenderOptions,
): string {
  const rawSteps = Array.isArray(rec.steps) ? rec.steps : [];
  if (!rawSteps.length) return "";
  const steps = compactDisplaySteps(rawSteps, opts.isRunning);
  if (!steps.length) return "";
  const defaultVisible = opts.defaultVisible ?? (opts.isRunning ? 4 : 3);
  const expanded = Boolean(opts.expanded);
  const order = opts.order ?? "desc";
  const shown =
    order === "asc"
      ? expanded
        ? steps
        : steps.slice(-defaultVisible)
      : (() => {
          const orderedSteps = steps.slice().reverse();
          return expanded ? orderedSteps : orderedSteps.slice(0, defaultVisible);
        })();
  const hiddenCount = Math.max(0, steps.length - defaultVisible);
  const hasMore = Boolean(opts.allowToggle && hiddenCount > 0);

  const rowsHtml = shown
    .map((step, idx) => {
      const isLatest = order === "asc" ? idx === shown.length - 1 : idx === 0;
      const isLiveStep =
        opts.isRunning && (step.status === "in_progress" || (!step.status && isLatest));
      const d = formatStepDisplay(step, isLiveStep);
      const isFailed = d.status === "failed" || d.status === "declined";
      const isInterrupted = !opts.isRunning && d.status === "in_progress";
      const hasRawTarget = Boolean(step.target && String(step.target).trim());
      const displayTarget =
        isInterrupted &&
        !hasRawTarget &&
        (d.target === t("stepStatusRunning") || d.target === t("stepReasoningActive"))
          ? t("stepStatusInterrupted")
          : d.target;
      const interruptedBadge = isInterrupted && displayTarget !== t("stepStatusInterrupted") ? t("stepStatusInterrupted") : "";
      const stepTooltip = isInterrupted
        ? [
            `${d.verb}${displayTarget ? `: ${displayTarget}` : ""}`,
            interruptedBadge ? `[${interruptedBadge}]` : "",
            step.detail && String(step.detail).trim() !== displayTarget ? String(step.detail).trim() : "",
            d.durationText ? `(${d.durationText})` : "",
          ]
            .filter(Boolean)
            .join("\n")
        : d.tooltip;
      const iconHtml = isLiveStep
        ? stepKindIcon(step.kind, step.action)
        : isFailed
          ? ICONS.xCircle
          : isInterrupted
            ? ICONS.history
            : ICONS.check;
      const iconColor = isLiveStep
        ? opts.tone
        : isFailed
          ? "var(--fg-err)"
          : isInterrupted
            ? "var(--fg-muted)"
            : "var(--fg-ok)";
      const rowCls = isLiveStep ? "is-active" : isFailed ? "is-failed" : "";
      const timeText = formatClockTime(step.ts);
      const stepKey = JSON.stringify([
        rec.call_id,
        step.item_id || "",
        step.ts,
        step.kind,
        step.action || "",
        step.target || step.label || "",
        step.detail || "",
      ]);
      const useNativeTitle = opts.useNativeTitle ?? !opts.compactRows;
      const rowTitleAttr = useNativeTitle ? ` title="${escapeHtml(stepTooltip)}"` : "";

      return `<div class="prog-step-item ${rowCls}"${rowTitleAttr}>
        <span class="prog-step-icon ${isLiveStep ? "is-pulse" : ""}" style="color:${iconColor};">${iconHtml}</span>
        <span class="prog-step-body">
          <span class="prog-step-verb tone-${d.tone}">${escapeHtml(d.verb)}</span>
          <span class="prog-step-target ${d.monoTarget ? "is-mono" : ""}" tabindex="0" data-step-tip="${escapeHtml(stepTooltip)}" data-step-key="${escapeHtml(stepKey)}">${escapeHtml(displayTarget)}</span>
          ${d.diffBadge ? `<span class="prog-step-badge is-diff">${escapeHtml(d.diffBadge)}</span>` : ""}
          ${d.exitBadge ? `<span class="prog-step-badge is-err">${escapeHtml(d.exitBadge)}</span>` : ""}
          ${interruptedBadge ? `<span class="prog-step-badge is-interrupted">${escapeHtml(interruptedBadge)}</span>` : ""}
        </span>
        <span class="prog-step-meta mono tabular">
          ${d.durationText ? `<span class="prog-step-dur">${escapeHtml(d.durationText)}</span>` : ""}
          <span>${escapeHtml(timeText)}</span>
        </span>
      </div>`;
    })
    .join("");

  const headerHtml = opts.showHeader
    ? `<div class="prog-sec-head"><h3 class="prog-sec-label">${ICONS.chart}<span>${escapeHtml(t("sbActivityTitle"))}</span><span class="prog-sec-count mono tabular">${steps.length}</span></h3>${
        opts.headerRightText ? `<span class="prog-sec-stats">${escapeHtml(opts.headerRightText)}</span>` : ""
      }</div>`
    : "";

  const toggleBtn = hasMore
    ? `<button type="button" class="prog-expand-btn" data-toggle-steps-expand="${escapeHtml(rec.call_id)}">${escapeHtml(
        expanded
          ? t("progCollapseSteps", { shown: defaultVisible })
          : t("progExpandSteps", { more: hiddenCount, n: steps.length }),
      )}</button>`
    : "";

  const listCls = opts.compactRows ? "prog-step-list is-compact-rows" : "prog-step-list";
  return `${headerHtml}<div class="${listCls}">${rowsHtml}</div>${toggleBtn}`;
}

export function renderCompactPlanBadge(rec: Pick<CodexCallPayload, "plan_done" | "plan_total" | "current_stage">): string {
  if (typeof rec.plan_total === "number" && rec.plan_total > 0) {
    const done = Math.min(rec.plan_total, Math.max(0, Number(rec.plan_done || 0)));
    const pct = Math.round((100 * done) / rec.plan_total);
    return `<span class="pill mono tabular">${escapeHtml(t("progPlanShort", { done, total: rec.plan_total, pct }))}</span>`;
  }
  if (rec.current_stage) {
    return `<span class="pill">${escapeHtml(stageLabel(rec.current_stage))}</span>`;
  }
  return "";
}

export function computeProgressSignature(rec: ProgressRecordLike | null | undefined): string {
  if (!rec) return "none";
  if (typeof rec.progress_revision === "number" && rec.progress_revision > 0) {
    return `rev:${rec.progress_revision}:${rec.status}:${getLang()}`;
  }
  const steps = rec.steps || [];
  const last = steps[steps.length - 1];
  return JSON.stringify([
    rec.status,
    rec.step_count || steps.length,
    rec.plan_done || 0,
    rec.plan_total || (rec.plan?.length || 0),
    rec.current_stage || "",
    rec.token_usage?.total_tokens || 0,
    last?.item_id || "",
    last?.status || "",
    last?.action || "",
    last?.target || last?.label || "",
    getLang(),
  ]);
}
