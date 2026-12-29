import { getLang, t } from "./i18n.js";
import { renderAgentIcon, type AgentIconStatus } from "./icons.js";
import {
  escapeHtml,
  engineDisplayLabel,
  engineShortBadgeLabel,
  normalizeExecutionEngine,
  type CustomEngineConfigPayload,
  type EngineSummaryPayload,
  type EngineTestResultPayload,
} from "./shared.js";

export interface CustomEngineDraftState {
  open: boolean;
  editingId: string | null;
  baseRevision: number | null;
  advancedOpen: boolean;
  saving: boolean;
  error: string | null;
  enabled: boolean;
  name: string;
  id: string;
  description: string;
  executable: string;
  argsText: string;
  readonlyArgsText: string;
  writeArgsText: string;
  promptTransport: "stdin" | "arg";
  promptArgTemplate: string;
  outputFormat: "text" | "json" | "jsonl";
  modelFlag: string;
  defaultModel: string;
  models: string[];
  modelsText: string;
  modelsArgsText: string;
  effortFlag: string;
  resumeFlag: string;
  versionArgs: string[];
  envNamesText: string;
  timeoutSec: number;
  supportsReadonly: boolean;
  supportsWorkspaceWrite: boolean;
}

export function formatArgListInput(args: string[] | null | undefined): string {
  if (!Array.isArray(args) || args.length === 0) return "";
  return args
    .map((arg) => {
      if (!arg) return '""';
      if (/[\s"']/.test(arg)) {
        if (!arg.includes('"')) return `"${arg}"`;
        if (!arg.includes("'")) return `'${arg}'`;
        return JSON.stringify(args);
      }
      return arg;
    })
    .join(" ");
}

function formatArgsSafely(args: string[] | null | undefined): string {
  if (!Array.isArray(args) || args.length === 0) return "";
  if (args.some((a) => a.includes('"') && a.includes("'"))) {
    return JSON.stringify(args);
  }
  return formatArgListInput(args);
}

export function createEmptyCustomEngineDraft(baseRevision: number | null = null): CustomEngineDraftState {
  return {
    open: false,
    editingId: null,
    baseRevision,
    advancedOpen: false,
    saving: false,
    error: null,
    enabled: true,
    name: "",
    id: "",
    description: "",
    executable: "",
    argsText: "",
    readonlyArgsText: "",
    writeArgsText: "",
    promptTransport: "stdin",
    promptArgTemplate: "{prompt}",
    outputFormat: "text",
    modelFlag: "",
    defaultModel: "",
    models: [],
    modelsText: "",
    modelsArgsText: "",
    effortFlag: "",
    resumeFlag: "",
    versionArgs: ["--version"],
    envNamesText: "",
    timeoutSec: 600,
    supportsReadonly: false,
    supportsWorkspaceWrite: true,
  };
}

export function customEngineDraftFromSummary(
  eng: EngineSummaryPayload,
  baseRevision: number | null = null,
): CustomEngineDraftState {
  const cfg = eng.custom_config;
  return {
    open: true,
    editingId: eng.id,
    baseRevision: baseRevision ?? (typeof eng.revision === "number" ? eng.revision : null),
    advancedOpen: Boolean(
      cfg?.readonly_args?.length ||
        cfg?.write_args?.length ||
        cfg?.model_flag ||
        cfg?.default_model ||
        cfg?.models?.length ||
        cfg?.models_args?.length ||
        cfg?.effort_flag ||
        cfg?.resume_flag ||
        cfg?.env_names?.length ||
        cfg?.enabled === false,
    ),
    saving: false,
    error: null,
    enabled: cfg?.enabled !== undefined ? Boolean(cfg.enabled) : eng.enabled !== false,
    name: cfg?.name || eng.name || "",
    id: eng.id,
    description: cfg?.description || eng.description || "",
    executable: cfg?.executable || eng.executable || "",
    argsText: formatArgsSafely(cfg?.args),
    readonlyArgsText: formatArgsSafely(cfg?.readonly_args),
    writeArgsText: formatArgsSafely(cfg?.write_args),
    promptTransport: cfg?.prompt_transport === "arg" ? "arg" : "stdin",
    promptArgTemplate: cfg?.prompt_arg_template ?? "{prompt}",
    outputFormat: cfg?.output_format === "json" ? "json" : cfg?.output_format === "jsonl" ? "jsonl" : "text",
    modelFlag: cfg?.model_flag || "",
    defaultModel: cfg?.default_model || eng.default_model || "",
    models: Array.isArray(cfg?.models) ? [...cfg.models] : Array.isArray(eng.configured_models) ? [...eng.configured_models] : Array.isArray(eng.models) ? [...eng.models] : [],
    modelsText: (Array.isArray(cfg?.models) ? cfg.models : Array.isArray(eng.configured_models) ? eng.configured_models : []).join("\n"),
    modelsArgsText: formatArgsSafely(cfg?.models_args),
    effortFlag: cfg?.effort_flag || "",
    resumeFlag: cfg?.resume_flag || "",
    versionArgs: Array.isArray(cfg?.version_args) ? [...cfg.version_args] : ["--version"],
    envNamesText: (cfg?.env_names || []).join(", "),
    timeoutSec: typeof cfg?.timeout_sec === "number" && cfg.timeout_sec >= 10 ? cfg.timeout_sec : 600,
    supportsReadonly: Boolean(cfg?.supports_readonly ?? eng.capabilities?.read_only),
    supportsWorkspaceWrite: cfg?.supports_workspace_write !== false,
  };
}

export function applyCustomEnginePreset(
  preset: "oneshot" | "jsonl" | "aider",
  prev: CustomEngineDraftState,
): CustomEngineDraftState {
  if (preset === "aider") {
    return {
      ...prev,
      error: null,
      advancedOpen: true,
      name: prev.editingId ? prev.name : "Aider CLI",
      id: prev.editingId ? prev.id : "",
      executable: "aider",
      argsText: "--yes-always --no-auto-commits --message-file -",
      readonlyArgsText: "--chat-mode ask",
      writeArgsText: "",
      promptTransport: "stdin",
      outputFormat: "text",
      modelFlag: "--model",
      defaultModel: "",
      resumeFlag: "",
      envNamesText: "OPENAI_API_KEY, ANTHROPIC_API_KEY",
      timeoutSec: 600,
      supportsReadonly: true,
      supportsWorkspaceWrite: true,
    };
  }
  if (preset === "jsonl") {
    return {
      ...prev,
      error: null,
      advancedOpen: true,
      name: prev.editingId ? prev.name : "Stream JSONL Agent",
      id: prev.editingId ? prev.id : "",
      executable: prev.executable || "my-agent",
      argsText: "run --output-format stream-json",
      readonlyArgsText: "--read-only",
      writeArgsText: "",
      promptTransport: "stdin",
      outputFormat: "jsonl",
      modelFlag: "--model",
      defaultModel: "",
      resumeFlag: "--resume",
      envNamesText: "",
      timeoutSec: 600,
      supportsReadonly: true,
      supportsWorkspaceWrite: true,
    };
  }
  return {
    ...prev,
    error: null,
    name: prev.editingId ? prev.name : "Local CLI Agent",
    id: prev.editingId ? prev.id : "",
    executable: prev.executable || "my-agent",
    argsText: "run",
    readonlyArgsText: "",
    writeArgsText: "",
    promptTransport: "stdin",
    outputFormat: "text",
    modelFlag: "--model",
    defaultModel: "",
    resumeFlag: "",
    envNamesText: "",
    timeoutSec: 600,
    supportsReadonly: false,
    supportsWorkspaceWrite: true,
  };
}

/** Parse space/newline/quoted tokens or a JSON string array into an argv list. */
export function parseArgListInput(raw: string): string[] {
  const trimmed = raw.trim();
  if (!trimmed) return [];
  if (trimmed.startsWith("[")) {
    try {
      const parsed = JSON.parse(trimmed);
      if (Array.isArray(parsed) && parsed.every((item) => typeof item === "string")) {
        return [...parsed];
      }
    } catch {
      // Fall through to shell-like token splitting.
    }
  }
  const out: string[] = [];
  let cur = "";
  let hasToken = false;
  let quote: '"' | "'" | null = null;
  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i];
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        cur += ch;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      hasToken = true;
      continue;
    }
    if (/\s/.test(ch)) {
      if (hasToken) {
        out.push(cur);
        cur = "";
        hasToken = false;
      }
      continue;
    }
    cur += ch;
    hasToken = true;
  }
  if (hasToken) out.push(cur);
  return out;
}

export function parseEnvNamesInput(raw: string): string[] {
  return raw
    .split(/[\s,;]+/)
    .map((s) => s.trim())
    .filter((s) => /^[A-Za-z_][A-Za-z0-9_]*$/.test(s));
}

export function parseModelListInput(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(/[\r\n,;]+/)) {
    const cleaned = part.trim();
    if (!cleaned || seen.has(cleaned)) continue;
    seen.add(cleaned);
    out.push(cleaned);
    if (out.length >= 120) break;
  }
  return out;
}

export function draftToCustomEnginePayload(
  draft: CustomEngineDraftState,
): { payload?: CustomEngineConfigPayload; error?: string } {
  const name = draft.name.trim();
  const executable = draft.executable.trim();
  if (!name) return { error: t("engErrNameRequired") };
  if (!executable) return { error: t("engErrExeRequired") };
  const readonlyArgs = parseArgListInput(draft.readonlyArgsText);
  const timeout = Math.max(10, Math.min(7200, Math.round(Number(draft.timeoutSec) || 600)));
  const parsedModels = draft.modelsText.trim() ? parseModelListInput(draft.modelsText) : [...draft.models];
  const payload: CustomEngineConfigPayload = {
    ...(draft.editingId ? { id: draft.editingId } : draft.id.trim() ? { id: draft.id.trim().toLowerCase() } : {}),
    name,
    description: draft.description.trim(),
    enabled: draft.enabled,
    executable,
    args: parseArgListInput(draft.argsText),
    readonly_args: readonlyArgs,
    write_args: parseArgListInput(draft.writeArgsText),
    prompt_transport: draft.promptTransport,
    prompt_arg_template: draft.promptArgTemplate,
    output_format: draft.outputFormat,
    model_flag: draft.modelFlag.trim(),
    default_model: draft.defaultModel.trim(),
    models: parsedModels,
    models_args: parseArgListInput(draft.modelsArgsText),
    effort_flag: draft.effortFlag.trim(),
    resume_flag: draft.resumeFlag.trim(),
    version_args: [...draft.versionArgs],
    env_names: parseEnvNamesInput(draft.envNamesText),
    timeout_sec: timeout,
    supports_readonly: Boolean(draft.supportsReadonly),
    supports_workspace_write: Boolean(draft.supportsWorkspaceWrite),
  };
  return { payload };
}

export function readCustomEngineDraftFromDom(
  idPrefix: string,
  base: CustomEngineDraftState,
): CustomEngineDraftState {
  const val = (suffix: string, fallback: string): string => {
    const el = document.getElementById(`${idPrefix}-eng-${suffix}`) as
      | HTMLInputElement
      | HTMLSelectElement
      | HTMLTextAreaElement
      | null;
    return el ? el.value : fallback;
  };
  const checked = (suffix: string, fallback: boolean): boolean => {
    const el = document.getElementById(`${idPrefix}-eng-${suffix}`) as HTMLInputElement | null;
    return el ? el.checked : fallback;
  };
  const hasName = Boolean(document.getElementById(`${idPrefix}-eng-name`));
  if (!hasName) return base;
  const rawTransport = val("transport", base.promptTransport);
  const rawFormat = val("output", base.outputFormat);
  const rawTimeout = Number(val("timeout", String(base.timeoutSec)));
  const hasModelsText = Boolean(document.getElementById(`${idPrefix}-eng-models`));
  const modelsText = hasModelsText ? val("models", base.modelsText) : base.modelsText;
  return {
    ...base,
    enabled: checked("enabled", base.enabled),
    name: val("name", base.name),
    id: base.editingId || val("id", base.id),
    executable: val("exe", base.executable),
    argsText: val("args", base.argsText),
    readonlyArgsText: val("readonly-args", base.readonlyArgsText),
    writeArgsText: val("write-args", base.writeArgsText),
    promptTransport: rawTransport === "arg" ? "arg" : "stdin",
    outputFormat: rawFormat === "json" ? "json" : rawFormat === "jsonl" ? "jsonl" : "text",
    modelFlag: val("model-flag", base.modelFlag),
    defaultModel: val("default-model", base.defaultModel),
    modelsText,
    models: hasModelsText ? parseModelListInput(modelsText) : base.models,
    modelsArgsText: val("models-args", base.modelsArgsText),
    effortFlag: val("effort-flag", base.effortFlag),
    resumeFlag: val("resume-flag", base.resumeFlag),
    envNamesText: val("env-names", base.envNamesText),
    timeoutSec: Number.isFinite(rawTimeout) && rawTimeout >= 10 ? rawTimeout : base.timeoutSec,
    supportsReadonly: checked("sup-ro", base.supportsReadonly),
    supportsWorkspaceWrite: checked("sup-rw", base.supportsWorkspaceWrite),
  };
}

export const ENGINE_UI_STYLES = `
.engine-grid {
  display: grid;
  gap: 3px;
  padding: 3px;
  border-radius: 10px;
  background: var(--fg-surface-2);
  border: 1px solid var(--fg-border);
}
.engine-grid.is-cols-1 { grid-template-columns: minmax(0, 1fr); }
.engine-grid.is-cols-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.engine-grid.is-cols-3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.engine-grid.is-cols-auto { grid-template-columns: repeat(auto-fit, minmax(118px, 1fr)); }
@media (max-width: 360px) {
  .engine-grid.is-cols-3 {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.engine-card-btn {
  display: flex; align-items: center; justify-content: flex-start; gap: 7px;
  min-width: 0; min-height: 32px; padding: 5px 8px; border-radius: 7.5px;
  border: 1px solid transparent; background: transparent;
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  line-height: 1.25; cursor: pointer; text-align: left;
  transition: border-color 150ms ease, background-color 150ms ease, color 150ms ease, box-shadow 150ms ease;
}
.engine-card-btn:hover:not(.is-active) {
  color: var(--fg-text);
  background: color-mix(in srgb, var(--fg-surface) 64%, transparent);
}
.engine-card-btn:focus-visible {
  outline: 2px solid color-mix(in srgb, var(--fg-accent) 60%, transparent);
  outline-offset: -1px;
}
.engine-card-btn.is-active {
  background: var(--fg-surface);
  border-color: color-mix(in srgb, var(--fg-accent) 44%, var(--fg-border));
  color: var(--fg-text);
  font-weight: var(--fg-w-semibold);
  box-shadow: 0 1px 3px rgba(31, 41, 51, 0.08);
}
.engine-card-btn.is-active .agent-icon.is-framed {
  background: var(--fg-surface-2);
  border-color: color-mix(in srgb, var(--agent-tone, var(--fg-accent)) 30%, var(--fg-border));
}
.engine-card-btn.is-active.is-violet-tone {
  border-color: color-mix(in srgb, var(--fg-violet) 48%, var(--fg-border));
}
.engine-card-btn.is-active.is-claude-tone {
  border-color: color-mix(in srgb, #d97757 52%, var(--fg-border));
}
.engine-card-btn.is-active.is-info-tone {
  border-color: color-mix(in srgb, var(--fg-info) 48%, var(--fg-border));
}
.engine-card-btn.is-active.is-teal-tone {
  border-color: color-mix(in srgb, var(--fg-ok) 46%, var(--fg-border));
}
.engine-card-btn.is-unavailable {
  opacity: 0.72;
}
.engine-card-name {
  flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.engine-card-meta {
  display: inline-flex; align-items: center; gap: 4px; flex: none;
}
.engine-badge-pill {
  gap: 4px;
}
.engine-custom-tag {
  font-size: 9px; padding: 1px 4px; border-radius: 4px;
  background: color-mix(in srgb, var(--fg-accent) 12%, transparent);
  color: var(--fg-accent); font-weight: var(--fg-w-semibold);
}
.engine-test-box {
  padding: 7px 9px; border-radius: 8px; font-size: 11px; line-height: 1.45;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-muted); word-break: break-word;
}
.engine-test-box.is-ok {
  border-color: color-mix(in srgb, var(--fg-ok) 38%, var(--fg-border));
  color: var(--fg-text);
}
.engine-test-box.is-err {
  border-color: color-mix(in srgb, var(--fg-err) 40%, var(--fg-border));
  color: var(--fg-err);
}
.engine-creator-panel {
  display: grid; gap: 9px; padding: 11px; border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--fg-accent) 36%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 4%, var(--fg-surface));
}
.engine-creator-embedded {
  display: grid; gap: 9px;
}
.engine-creator-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
}
.engine-creator-title {
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.engine-creator-close {
  height: 24px; padding: 0 8px; font-size: 11px;
}
.engine-preset-row {
  display: flex; align-items: center; flex-wrap: wrap; gap: 5px;
}
.engine-preset-label {
  font-size: 11px; color: var(--fg-subtle);
}
.engine-creator-adv-btn {
  justify-self: start;
}
.engine-preset-btn {
  height: 22px; padding: 0 8px; border-radius: 999px; font-size: 11px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  color: var(--fg-muted); cursor: pointer;
}
.engine-preset-btn:hover {
  border-color: var(--fg-accent); color: var(--fg-text);
}
.engine-form-grid {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px;
}
.engine-form-field {
  display: grid; gap: 3px; min-width: 0;
}
.engine-form-field.is-full {
  grid-column: 1 / -1;
}
.engine-form-field label {
  font-size: 11px; color: var(--fg-muted); font-weight: var(--fg-w-medium);
}
.engine-form-field input, .engine-form-field select, .engine-form-field textarea {
  width: 100%; min-width: 0; box-sizing: border-box;
}
.engine-check-row {
  display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--fg-muted);
  cursor: pointer;
}
.engine-check-row input { width: auto; }
.engine-creator-foot {
  display: flex; align-items: center; justify-content: flex-end; gap: 6px;
}
`;

const FALLBACK_BUILTIN_ENGINES: EngineSummaryPayload[] = [
  {
    id: "codex",
    name: "Codex Native",
    name_zh: "Codex 原生",
    builtin: true,
    kind: "codex",
    account_policy: "codex_pool",
    enabled: true,
    installed: true,
    ready: true,
    version: null,
    executable: null,
    capabilities: {
      streaming: true,
      resume: true,
      tools: true,
      read_only: true,
      workspace_write: true,
      model_selection: true,
      reasoning_effort: true,
      image_generation: true,
    },
    warnings: [],
  },
  {
    id: "pi",
    name: "Pi Agent",
    name_zh: "Pi Agent",
    builtin: true,
    kind: "pi",
    account_policy: "codex_pool",
    enabled: true,
    installed: false,
    ready: false,
    version: null,
    executable: null,
    capabilities: {
      streaming: true,
      resume: true,
      tools: true,
      read_only: true,
      workspace_write: true,
      model_selection: true,
      reasoning_effort: true,
    },
    warnings: [],
  },
  {
    id: "claude-code",
    name: "Claude Code",
    name_zh: "Claude Code",
    builtin: true,
    kind: "claude-code",
    account_policy: "independent",
    enabled: true,
    installed: false,
    ready: false,
    version: null,
    executable: null,
    capabilities: {
      streaming: true,
      resume: true,
      tools: true,
      read_only: true,
      workspace_write: true,
      model_selection: true,
      reasoning_effort: true,
    },
    warnings: [],
  },
  {
    id: "gemini-cli",
    name: "Gemini CLI",
    name_zh: "Gemini CLI",
    builtin: true,
    kind: "gemini-cli",
    account_policy: "independent",
    enabled: true,
    installed: false,
    ready: false,
    version: null,
    executable: null,
    capabilities: {
      streaming: true,
      resume: true,
      tools: true,
      read_only: true,
      workspace_write: true,
      model_selection: true,
      reasoning_effort: false,
    },
    warnings: [],
  },
  {
    id: "opencode",
    name: "OpenCode",
    name_zh: "OpenCode",
    builtin: true,
    kind: "opencode",
    account_policy: "independent",
    enabled: true,
    installed: false,
    ready: false,
    version: null,
    executable: null,
    capabilities: {
      streaming: true,
      resume: true,
      tools: true,
      read_only: true,
      workspace_write: true,
      model_selection: true,
      reasoning_effort: true,
    },
    warnings: [],
  },
];

export function resolveEngineCatalog(
  engines?: EngineSummaryPayload[] | null,
  activeEngineId?: string | null,
): EngineSummaryPayload[] {
  const list = Array.isArray(engines) && engines.length > 0 ? [...engines] : [...FALLBACK_BUILTIN_ENGINES];
  const active = normalizeExecutionEngine(activeEngineId);
  if (active && !list.some((e) => e.id === active)) {
    list.push({
      id: active,
      name: engineDisplayLabel(active),
      builtin: false,
      kind: "custom",
      account_policy: "independent",
      enabled: true,
      installed: false,
      ready: false,
      version: null,
      executable: null,
      capabilities: {
        streaming: false,
        resume: false,
        tools: true,
        read_only: false,
        workspace_write: true,
        model_selection: false,
        reasoning_effort: false,
      },
      warnings: [],
    });
  }
  return list;
}

export function renderEngineBadge(
  engine: string | null | undefined,
  engines?: EngineSummaryPayload[] | null,
): string {
  const norm = normalizeExecutionEngine(engine);
  if (norm === "codex") return "";
  const label = engineShortBadgeLabel(norm, engines);
  const cls = norm === "pi" ? "intel-pill-violet" : "pill-ok";
  return `<span class="pill ${cls} mono engine-badge-pill">${renderAgentIcon(norm, { size: "xs", label })}<span>${escapeHtml(label)}</span></span>`;
}

export function renderEngineChip(
  engine: string | null | undefined,
  engines?: EngineSummaryPayload[] | null,
  opts?: { includeCodex?: boolean; mono?: boolean; labelOverride?: string },
): string {
  const norm = normalizeExecutionEngine(engine);
  if (norm === "codex" && !opts?.includeCodex) return "";
  const label =
    opts?.labelOverride ||
    (norm === "codex"
      ? "Codex"
      : norm === "pi"
        ? t("sbChipEnginePi")
        : engineShortBadgeLabel(norm, engines));
  if (!label) return "";
  const toneCls = norm === "pi" ? "is-mode-auto" : norm === "codex" ? "is-strat-codex" : "is-on";
  const monoCls = opts?.mono ? " mono" : "";
  return `<span class="sb-chip ${toneCls}${monoCls}">${renderAgentIcon(norm, { size: "xs", label })}<span>${escapeHtml(label)}</span></span>`;
}

function engineTooltip(eng: EngineSummaryPayload): string {
  if (eng.id === "codex") return t("sbEngineCodexTip");
  if (eng.id === "pi") return t("sbEnginePiTip");
  if (eng.id === "claude-code") return t("sbEngineClaudeTip");
  if (eng.id === "gemini-cli") return t("sbEngineGeminiTip");
  if (eng.id === "opencode") return t("sbEngineOpencodeTip");
  return eng.description_zh && getLang() === "zh"
    ? eng.description_zh
    : eng.description || t("sbEngineCustomTip");
}

function shortenPath(p: string | null | undefined): string {
  if (!p) return "—";
  return p.length > 44 ? `…${p.slice(-42)}` : p;
}

export function isEngineVisibleInSidebar(
  engineId: string,
  visibility: { mode?: "all" | "selected"; ids?: string[] } | null | undefined,
): boolean {
  if (!visibility || visibility.mode !== "selected") return true;
  const ids = Array.isArray(visibility.ids) ? visibility.ids : [];
  return ids.includes(engineId);
}

export function resolveSidebarEngineCatalog(
  catalog: EngineSummaryPayload[],
  visibility: { mode?: "all" | "selected"; ids?: string[] } | null | undefined,
  activeEngineId?: string | null,
): {
  visibleEngines: EngineSummaryPayload[];
  hiddenIds: Set<string>;
  activeIsHidden: boolean;
} {
  if (!visibility || visibility.mode !== "selected") {
    return { visibleEngines: catalog, hiddenIds: new Set(), activeIsHidden: false };
  }
  const allowed = new Set(Array.isArray(visibility.ids) ? visibility.ids : []);
  const hiddenIds = new Set<string>();
  const visibleEngines: EngineSummaryPayload[] = [];
  for (const eng of catalog) {
    if (allowed.has(eng.id)) {
      visibleEngines.push(eng);
    } else {
      hiddenIds.add(eng.id);
    }
  }
  const normActive = activeEngineId ? normalizeExecutionEngine(activeEngineId) : "";
  const activeObj = normActive ? catalog.find((e) => e.id === normActive) : undefined;
  const activeIsHidden = Boolean(activeObj && hiddenIds.has(activeObj.id));
  if (activeIsHidden && activeObj) {
    visibleEngines.unshift(activeObj);
  }
  return { visibleEngines, hiddenIds, activeIsHidden };
}

export function renderEngineSelectorGrid(opts: {
  dataPrefix: "orch" | "set";
  selectedEngine: string;
  engines: EngineSummaryPayload[];
  statusKnown: boolean;
  hiddenIds?: Set<string>;
  emptyHint?: string;
}): string {
  const { dataPrefix, selectedEngine, engines, statusKnown, hiddenIds, emptyHint } = opts;
  const normSelected = normalizeExecutionEngine(selectedEngine);
  if (!engines.length) {
    return `<div class="engine-empty-hint">${escapeHtml(emptyHint || t("sbEnginesHiddenEmpty"))}</div>`;
  }
  const colsCls =
    engines.length === 1
      ? "is-cols-1"
      : engines.length === 2 || engines.length === 4
        ? "is-cols-2"
        : engines.length === 3
          ? "is-cols-3"
          : "is-cols-auto";
  return `<div class="engine-grid ${colsCls}" data-engine-count="${engines.length}" role="group" aria-label="${escapeHtml(t("sbEngineTitle"))}">
    ${engines
      .map((eng) => {
        const isActive = eng.id === normSelected;
        const isHidden = Boolean(hiddenIds?.has(eng.id));
        const label =
          eng.id === "codex"
            ? t("sbEngineCodex")
            : eng.id === "pi"
              ? t("sbEnginePi")
              : getLang() === "zh"
                ? eng.name_zh || eng.name
                : eng.name;
        const toneCls =
          eng.id === "pi"
            ? "is-violet-tone"
            : eng.id === "claude-code"
              ? "is-claude-tone"
              : eng.id === "gemini-cli"
                ? "is-info-tone"
                : eng.account_policy === "independent"
                  ? "is-teal-tone"
                  : "";
        const iconStatus: AgentIconStatus = !statusKnown
          ? "unknown"
          : !eng.enabled
            ? "disabled"
            : eng.ready
              ? "ready"
              : "missing";
        const unavailableCls = statusKnown && !eng.ready && eng.id !== "codex" && eng.id !== "pi" ? "is-unavailable" : "";
        const tagsHtml = `${isHidden ? `<span class="engine-custom-tag">${escapeHtml(t("sbEngineHiddenTag"))}</span>` : ""}${!eng.builtin ? `<span class="engine-custom-tag">${escapeHtml(t("engCustomTag"))}</span>` : ""}`;
        return `<button type="button" class="engine-card-btn ${isActive ? `is-active ${toneCls}` : ""} ${unavailableCls}" data-${dataPrefix}-engine="${escapeHtml(eng.id)}" aria-pressed="${isActive}" data-opt-tip="${escapeHtml(engineTooltip(eng))}">
          ${renderAgentIcon(eng.id, { size: "sm", framed: true, status: iconStatus, label })}
          <span class="engine-card-name">${escapeHtml(label)}</span>
          ${tagsHtml ? `<span class="engine-card-meta">${tagsHtml}</span>` : ""}
        </button>`;
      })
      .join("")}
  </div>`;
}

function formatEngineVersion(ver: string | null | undefined): string {
  const s = (ver || "").trim();
  if (!s) return "";
  return /^\d/.test(s) ? `v${s}` : s;
}

export function renderExternalEngineStatusPill(
  eng: EngineSummaryPayload | undefined,
  loading: boolean,
): string {
  if (!eng || loading) {
    return `<span class="pill">${escapeHtml(t("piStatusLoading"))}</span>`;
  }
  const name = getLang() === "zh" ? eng.name_zh || eng.name : eng.name;
  if (!eng.enabled) {
    return `<span class="pill pill-err">${escapeHtml(t("engStatusDisabled", { name }))}</span>`;
  }
  if (eng.ready) {
    const label = eng.version
      ? `${name} ${formatEngineVersion(eng.version)} · ${getLang() === "zh" ? "已就绪" : "Ready"}`
      : t("engStatusReady", { name });
    return `<span class="pill pill-ok mono">${escapeHtml(label)}</span>`;
  }
  return `<span class="pill pill-run">${escapeHtml(t("engStatusNotInstalled", { name }))}</span>`;
}

export function renderCustomEngineCreatorPanel(opts: {
  idPrefix: string;
  draft: CustomEngineDraftState;
  embedded?: boolean;
}): string {
  const { idPrefix, draft, embedded = false } = opts;
  if (!draft.open) return "";
  const isEdit = Boolean(draft.editingId);
  const inputCls = idPrefix === "d" ? "orch-input" : "sb-input";
  const selectCls = idPrefix === "d" ? "orch-select" : "sb-select";

  const bodyHtml = `${
    !isEdit
      ? `<div class="engine-preset-row">
          <span class="engine-preset-label">${escapeHtml(t("engCreatorPresetLabel"))}:</span>
          <button type="button" class="engine-preset-btn" data-engine-preset="oneshot">${escapeHtml(t("engPresetOneshot"))}</button>
          <button type="button" class="engine-preset-btn" data-engine-preset="jsonl">${escapeHtml(t("engPresetJsonl"))}</button>
          <button type="button" class="engine-preset-btn" data-engine-preset="aider">${escapeHtml(t("engPresetAider"))}</button>
        </div>`
      : ""
  }
    ${draft.error ? `<div class="gr-err">${escapeHtml(draft.error)}</div>` : ""}
    <div class="engine-form-grid">
      <div class="engine-form-field">
        <label for="${idPrefix}-eng-name">${escapeHtml(t("engFieldName"))}</label>
        <input id="${idPrefix}-eng-name" class="${inputCls}" type="text" maxlength="60" placeholder="${escapeHtml(t("engFieldNamePh"))}" value="${escapeHtml(draft.name)}" />
      </div>
      <div class="engine-form-field">
        <label for="${idPrefix}-eng-id">${escapeHtml(t("engFieldId"))}</label>
        <input id="${idPrefix}-eng-id" class="${inputCls} mono" type="text" maxlength="48" placeholder="${escapeHtml(t("engFieldIdPh"))}" value="${escapeHtml(draft.id)}" ${isEdit ? "disabled" : ""} />
      </div>
      <div class="engine-form-field is-full">
        <label for="${idPrefix}-eng-exe">${escapeHtml(t("engFieldExe"))}</label>
        <input id="${idPrefix}-eng-exe" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("engFieldExePh"))}" value="${escapeHtml(draft.executable)}" />
      </div>
      <div class="engine-form-field is-full">
        <label for="${idPrefix}-eng-args">${escapeHtml(t("engFieldArgs"))}</label>
        <input id="${idPrefix}-eng-args" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("engFieldArgsPh"))}" value="${escapeHtml(draft.argsText)}" />
      </div>
      <div class="engine-form-field">
        <label for="${idPrefix}-eng-transport">${escapeHtml(t("engFieldTransport"))}</label>
        <select id="${idPrefix}-eng-transport" class="${selectCls} fg-select-styled">
          <option value="stdin" ${draft.promptTransport === "stdin" ? "selected" : ""}>${escapeHtml(t("engTransportStdin"))}</option>
          <option value="arg" ${draft.promptTransport === "arg" ? "selected" : ""}>${escapeHtml(t("engTransportArg"))}</option>
        </select>
      </div>
      <div class="engine-form-field">
        <label for="${idPrefix}-eng-output">${escapeHtml(t("engFieldOutput"))}</label>
        <select id="${idPrefix}-eng-output" class="${selectCls} fg-select-styled">
          <option value="text" ${draft.outputFormat === "text" ? "selected" : ""}>${escapeHtml(t("engOutputText"))}</option>
          <option value="json" ${draft.outputFormat === "json" ? "selected" : ""}>${escapeHtml(t("engOutputJson"))}</option>
          <option value="jsonl" ${draft.outputFormat === "jsonl" ? "selected" : ""}>${escapeHtml(t("engOutputJsonl"))}</option>
        </select>
      </div>
    </div>
    <button type="button" class="agy-adv-btn engine-creator-adv-btn ${draft.advancedOpen ? "is-open" : ""}" data-engine-creator-adv aria-expanded="${draft.advancedOpen}">
      <span>${escapeHtml(t("engFieldAdvancedToggle"))}</span>
      <span aria-hidden="true">${draft.advancedOpen ? "▴" : "▾"}</span>
    </button>
    ${
      draft.advancedOpen
        ? `<div class="engine-form-grid">
            <div class="engine-form-field is-full">
              <label for="${idPrefix}-eng-readonly-args">${escapeHtml(t("engFieldReadonlyArgs"))}</label>
              <input id="${idPrefix}-eng-readonly-args" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("engFieldReadonlyArgsPh"))}" value="${escapeHtml(draft.readonlyArgsText)}" />
            </div>
            <div class="engine-form-field is-full">
              <label for="${idPrefix}-eng-write-args">${escapeHtml(t("engFieldWriteArgs"))}</label>
              <input id="${idPrefix}-eng-write-args" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("engFieldWriteArgsPh"))}" value="${escapeHtml(draft.writeArgsText)}" />
            </div>
            <div class="engine-form-field">
              <label for="${idPrefix}-eng-model-flag">${escapeHtml(t("engFieldModelFlag"))}</label>
              <input id="${idPrefix}-eng-model-flag" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("engFieldModelFlagPh"))}" value="${escapeHtml(draft.modelFlag)}" />
            </div>
            <div class="engine-form-field">
              <label for="${idPrefix}-eng-default-model">${escapeHtml(t("engFieldDefaultModel"))}</label>
              <input id="${idPrefix}-eng-default-model" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("engFieldDefaultModelPh"))}" value="${escapeHtml(draft.defaultModel)}" />
            </div>
            <div class="engine-form-field">
              <label for="${idPrefix}-eng-effort-flag">${escapeHtml(t("agentsEffortFlagLabel"))}</label>
              <input id="${idPrefix}-eng-effort-flag" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("agentsEffortFlagPh"))}" value="${escapeHtml(draft.effortFlag)}" />
            </div>
            <div class="engine-form-field">
              <label for="${idPrefix}-eng-models-args">${escapeHtml(t("agentsModelsArgsLabel"))}</label>
              <input id="${idPrefix}-eng-models-args" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("agentsModelsArgsPh"))}" value="${escapeHtml(draft.modelsArgsText)}" />
            </div>
            <div class="engine-form-field is-full">
              <label for="${idPrefix}-eng-models">${escapeHtml(t("agentsModelsListLabel"))}</label>
              <textarea id="${idPrefix}-eng-models" class="${inputCls} mono" rows="3" placeholder="${escapeHtml(t("agentsModelsListPh"))}">${escapeHtml(draft.modelsText)}</textarea>
            </div>
            <div class="engine-form-field">
              <label for="${idPrefix}-eng-resume-flag">${escapeHtml(t("engFieldResumeFlag"))}</label>
              <input id="${idPrefix}-eng-resume-flag" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("engFieldResumeFlagPh"))}" value="${escapeHtml(draft.resumeFlag)}" />
            </div>
            <div class="engine-form-field">
              <label for="${idPrefix}-eng-timeout">${escapeHtml(t("engFieldTimeout"))}</label>
              <input id="${idPrefix}-eng-timeout" class="${inputCls} mono" type="number" min="10" max="7200" value="${escapeHtml(String(draft.timeoutSec))}" />
            </div>
            <div class="engine-form-field is-full">
              <label for="${idPrefix}-eng-env-names">${escapeHtml(t("engFieldEnvNames"))}</label>
              <input id="${idPrefix}-eng-env-names" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("engFieldEnvNamesPh"))}" value="${escapeHtml(draft.envNamesText)}" />
            </div>
            <div class="engine-form-field is-full">
              <label class="engine-check-row"><input id="${idPrefix}-eng-enabled" type="checkbox" ${draft.enabled ? "checked" : ""} /><span>${escapeHtml(t("agentsEnabledLabel"))}</span></label>
              <label class="engine-check-row"><input id="${idPrefix}-eng-sup-ro" type="checkbox" ${draft.supportsReadonly ? "checked" : ""} /><span>${escapeHtml(t("engFieldSupportsReadonly"))}</span></label>
              <label class="engine-check-row"><input id="${idPrefix}-eng-sup-rw" type="checkbox" ${draft.supportsWorkspaceWrite ? "checked" : ""} /><span>${escapeHtml(t("engFieldSupportsWrite"))}</span></label>
            </div>
          </div>`
        : ""
    }
    <div class="engine-creator-foot">
      <button type="button" class="btn btn-subtle" data-engine-creator-close ${draft.saving ? "disabled" : ""}>${escapeHtml(t("engBtnCancel"))}</button>
      <button type="button" class="btn btn-primary" data-engine-creator-save ${draft.saving ? "disabled" : ""}><span>${escapeHtml(draft.saving ? t("engBtnSaving") : t("engBtnSave"))}</span></button>
    </div>`;

  if (embedded) {
    return `<div class="engine-creator-embedded">${bodyHtml}</div>`;
  }
  return `<section class="engine-creator-panel">
    <div class="engine-creator-head">
      <span class="engine-creator-title">${escapeHtml(isEdit ? t("engCreatorTitleEdit") : t("engCreatorTitleAdd"))}</span>
      <button type="button" class="btn btn-subtle engine-creator-close" data-engine-creator-close>${escapeHtml(t("engBtnCancel"))}</button>
    </div>
    ${bodyHtml}
  </section>`;
}
