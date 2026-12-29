import { getLang, t } from "./i18n.js";
import { ICONS, renderAgentIcon, type AgentIconStatus } from "./icons.js";
import {
  isEngineVisibleInSidebar,
  renderCustomEngineCreatorPanel,
  renderExternalEngineStatusPill,
  resolveEngineCatalog,
  type CustomEngineDraftState,
} from "./engine-ui.js";
import {
  escapeHtml,
  type EngineImportPreviewPayload,
  type EngineSummaryPayload,
  type EngineTestResultPayload,
  type GlobalRulesPayload,
  type PiAgentStatusPayload,
  type SidebarEngineVisibility,
} from "./shared.js";

export type AgentsFilterMode = "all" | "ready" | "custom";
export type AgentsPanelMode = "none" | "add_ai" | "add_manual" | "import_export";

export interface AgentsImportState {
  open: boolean;
  jsonText: string;
  conflictPolicy: "skip" | "overwrite";
  preview: EngineImportPreviewPayload | null;
  previewRevision: number | null;
  previewPolicy: "skip" | "overwrite" | null;
  previewJson: string | null;
  previewSeq: number;
  exportJson: string | null;
  busy: boolean;
  error: string | null;
}

export interface AgentsQuickAddState {
  open: boolean;
  name: string;
  desc: string;
  launching: boolean;
}

export interface AgentsModelCatalogDraft {
  engineId: string | null;
  baseRevision: number | null;
  defaultModel: string;
  configuredModels: string[];
  discoveredModels: string[];
  presetModels: string[];
  mode: "auto" | "selected";
  selectedModels: string[];
  manualInput: string;
  searchQuery: string;
  dirty: boolean;
  saving: boolean;
  savedPulse: boolean;
  saveError: string | null;
  discovering: boolean;
}

export function createEmptyAgentsImportState(): AgentsImportState {
  return {
    open: false,
    jsonText: "",
    conflictPolicy: "skip",
    preview: null,
    previewRevision: null,
    previewPolicy: null,
    previewJson: null,
    previewSeq: 0,
    exportJson: null,
    busy: false,
    error: null,
  };
}

export function createEmptyAgentsQuickAddState(): AgentsQuickAddState {
  return {
    open: false,
    name: "",
    desc: "",
    launching: false,
  };
}

export function invalidateAgentsImportPreview(state: AgentsImportState): void {
  state.previewSeq += 1;
  state.preview = null;
  state.previewRevision = null;
  state.previewPolicy = null;
  state.previewJson = null;
}

export function createEmptyAgentsModelDraft(): AgentsModelCatalogDraft {
  return {
    engineId: null,
    baseRevision: null,
    defaultModel: "",
    configuredModels: [],
    discoveredModels: [],
    presetModels: [],
    mode: "auto",
    selectedModels: [],
    manualInput: "",
    searchQuery: "",
    dirty: false,
    saving: false,
    savedPulse: false,
    saveError: null,
    discovering: false,
  };
}

function dedupeStrings(items: string[] | null | undefined, maxItems = 120): string[] {
  if (!Array.isArray(items)) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of items) {
    if (typeof raw !== "string") continue;
    const clean = raw.trim();
    if (!clean || seen.has(clean)) continue;
    seen.add(clean);
    out.push(clean);
    if (out.length >= maxItems) break;
  }
  return out;
}

export function getDraftCandidateModels(draft: AgentsModelCatalogDraft): string[] {
  return dedupeStrings(
    [
      ...draft.selectedModels,
      ...draft.discoveredModels,
      ...draft.configuredModels,
      ...draft.presetModels,
    ],
    240,
  );
}

export function getEffectiveDraftSelectedModels(draft: AgentsModelCatalogDraft): string[] {
  if (draft.mode === "auto") {
    return getDraftCandidateModels(draft);
  }
  return dedupeStrings(draft.selectedModels);
}

export function modelDraftFromEngine(
  eng: EngineSummaryPayload,
  baseRevision: number | null = null,
): AgentsModelCatalogDraft {
  const configured = dedupeStrings(
    Array.isArray(eng.configured_models)
      ? eng.configured_models
      : Array.isArray(eng.custom_config?.models)
        ? eng.custom_config.models
        : [],
  );
  const discovered = dedupeStrings(eng.discovered_models);
  const preset = dedupeStrings(eng.preset_models);
  const mode: "auto" | "selected" = eng.model_selection_mode === "selected" ? "selected" : "auto";
  const selected =
    mode === "selected"
      ? dedupeStrings(eng.selected_models ?? eng.models ?? [])
      : dedupeStrings(eng.models ?? [...discovered, ...configured, ...preset]);
  return {
    engineId: eng.id,
    baseRevision,
    defaultModel: eng.default_model || "",
    configuredModels: configured,
    discoveredModels: discovered,
    presetModels: preset,
    mode,
    selectedModels: selected,
    manualInput: "",
    searchQuery: "",
    dirty: false,
    saving: false,
    savedPulse: false,
    saveError: null,
    discovering: false,
  };
}

export const AGENTS_HUB_STYLES = `
.agents-hub {
  display: grid; gap: 12px;
}
.agents-topbar {
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
}
.agents-topbar-left {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0;
}
.agents-hub-title {
  display: inline-flex; align-items: center; gap: 7px;
  font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.agents-hub-actions {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
}
.agents-icon-btn {
  width: 30px; height: 28px; padding: 0; justify-content: center;
}
.agents-filter-seg {
  display: inline-flex; gap: 2px; padding: 2px; border-radius: 9px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
}
.agents-filter-btn {
  display: inline-flex; align-items: center; gap: 5px;
  height: 24px; padding: 0 9px; border: 0; border-radius: 7px;
  background: transparent; color: var(--fg-muted); font-size: var(--fg-fs-xs);
  font-weight: var(--fg-w-medium); cursor: pointer; white-space: nowrap;
  transition: background-color 130ms ease, color 130ms ease;
}
.agents-filter-btn:hover:not(.is-active) {
  color: var(--fg-text);
}
.agents-filter-btn.is-active {
  background: var(--fg-surface); color: var(--fg-text);
  font-weight: var(--fg-w-semibold); box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}
.agents-sheet {
  display: grid; gap: 10px; padding: 12px 14px; border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--fg-accent) 34%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 4%, var(--fg-surface));
  box-shadow: 0 6px 20px color-mix(in srgb, var(--fg-accent) 8%, transparent);
}
.agents-sheet-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.agents-sheet-title {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.agents-sheet-title svg { color: var(--fg-accent); flex: none; }
.agents-sheet-close {
  width: 26px; height: 26px; padding: 0; justify-content: center; font-size: 15px; line-height: 1;
}
.agents-chip-row {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
}
.agents-starter-chip {
  display: inline-flex; align-items: center; gap: 4px;
  height: 24px; padding: 0 9px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-muted); font-size: 11px; font-weight: var(--fg-w-medium);
  cursor: pointer; transition: border-color 130ms ease, color 130ms ease, background-color 130ms ease;
}
.agents-starter-chip:hover {
  border-color: color-mix(in srgb, var(--fg-accent) 52%, var(--fg-border));
  color: var(--fg-accent);
  background: color-mix(in srgb, var(--fg-accent) 6%, var(--fg-surface));
}
.agents-sheet-foot {
  display: flex; align-items: center; justify-content: flex-end; gap: 6px; flex-wrap: wrap;
}
.agents-composer {
  display: grid; width: 100%; box-sizing: border-box;
  border-radius: 11px; border: 1px solid var(--fg-border-strong);
  background: var(--fg-surface);
  overflow: hidden;
  transition: border-color 140ms ease, box-shadow 140ms ease;
}
.agents-composer:focus-within {
  border-color: var(--fg-accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--fg-accent) 16%, transparent);
}
.agents-composer-input {
  width: 100%; box-sizing: border-box; display: block;
  border: 0; outline: none; background: transparent;
  padding: 10px 12px 8px; margin: 0;
  color: var(--fg-text); font-family: var(--fg-sans);
  font-size: var(--fg-fs-sm); line-height: 1.55;
  min-height: 54px; max-height: 160px;
  field-sizing: content; resize: none;
}
.agents-composer-input::placeholder {
  color: var(--fg-subtle);
}
.agents-composer-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
  padding: 6px 8px 6px 11px;
  border-top: 1px solid color-mix(in srgb, var(--fg-border) 68%, transparent);
  background: color-mix(in srgb, var(--fg-surface-2) 55%, var(--fg-surface));
}
.agents-composer-hint {
  display: inline-flex; align-items: center; gap: 8px;
  font-size: 11px; color: var(--fg-subtle);
}
.agents-composer-kbd {
  padding: 1px 5px; border-radius: 5px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  font-family: var(--fg-mono); font-size: 10px; color: var(--fg-muted);
}
.agents-workspace {
  display: grid; grid-template-columns: minmax(236px, 286px) minmax(0, 1fr); gap: 12px; align-items: start;
}
@media (max-width: 820px) {
  .agents-workspace { grid-template-columns: minmax(0, 1fr); }
}
.agents-list-col {
  display: grid; gap: 7px;
}
.agents-vis-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
  padding: 6px 9px; border-radius: 9px; border: 1px solid var(--fg-border);
  background: var(--fg-surface-2); font-size: 11px; color: var(--fg-muted);
}
.agents-vis-bar-title {
  display: inline-flex; align-items: center; gap: 5px;
  font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.agents-list {
  display: grid; gap: 6px;
}
.agents-list-item {
  display: flex; align-items: center; gap: 6px; padding: 0 8px 0 0; border-radius: 10px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-text);
  transition: border-color 140ms ease, background-color 140ms ease, box-shadow 140ms ease;
}
.agents-list-item:hover {
  border-color: color-mix(in srgb, var(--fg-accent) 44%, var(--fg-border));
}
.agents-list-item.is-selected {
  border-color: color-mix(in srgb, var(--fg-accent) 66%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 7%, var(--fg-surface));
  box-shadow: 0 2px 10px color-mix(in srgb, var(--fg-accent) 12%, transparent);
}
.agents-list-item.is-disabled {
  opacity: 0.72;
}
.agents-list-select {
  flex: 1 1 auto; min-width: 0; display: flex; align-items: center; gap: 9px; padding: 9px 4px 9px 10px;
  border: 0; background: transparent; color: inherit; text-align: left; cursor: pointer;
}
.agents-list-body {
  flex: 1 1 auto; min-width: 0; display: grid; gap: 3px;
}
.agents-list-row {
  display: flex; align-items: center; gap: 6px; min-width: 0;
}
.agents-list-name {
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text);
  min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.agents-list-meta {
  display: flex; align-items: center; gap: 5px; flex-wrap: wrap;
  font-size: 11px; color: var(--fg-subtle);
}
.agents-vis-pill {
  flex: none; display: inline-flex; align-items: center; gap: 4px;
  height: 24px; padding: 0 7px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  color: var(--fg-subtle); font-size: 11px; font-weight: var(--fg-w-medium);
  cursor: pointer; white-space: nowrap;
  transition: border-color 130ms ease, background-color 130ms ease, color 130ms ease;
}
.agents-vis-pill:hover {
  border-color: color-mix(in srgb, var(--fg-accent) 48%, var(--fg-border));
  color: var(--fg-text);
}
.agents-vis-pill.is-shown {
  border-color: color-mix(in srgb, var(--fg-accent) 44%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface));
  color: var(--fg-accent);
}
.agents-detail-card {
  display: grid; gap: 11px; padding: 13px 14px; border-radius: 12px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
}
.agents-detail-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.agents-detail-title {
  display: flex; align-items: center; gap: 7px; flex-wrap: wrap;
  font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.agents-section {
  display: grid; gap: 9px; padding: 11px 12px; border-radius: 10px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
}
.agents-subbox-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.agents-subbox-title {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.agents-model-controls {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.agents-switch-label {
  display: inline-flex; align-items: center; gap: 7px;
  font-size: var(--fg-fs-xs); color: var(--fg-muted); cursor: pointer; user-select: none;
}
.agents-search-wrap {
  position: relative; display: flex; align-items: center;
}
.agents-search-icon {
  position: absolute; left: 9px; display: inline-flex; color: var(--fg-subtle); pointer-events: none;
}
.agents-search-input {
  width: 100%; padding-left: 29px !important; padding-right: 28px !important;
}
.agents-search-clear {
  position: absolute; right: 6px; width: 20px; height: 20px; padding: 0; border: 0; border-radius: 999px;
  background: transparent; color: var(--fg-subtle); cursor: pointer; font-size: 13px;
  display: inline-flex; align-items: center; justify-content: center;
}
.agents-search-clear:hover {
  background: var(--fg-surface-2); color: var(--fg-text);
}
.agents-model-chips {
  display: flex; align-items: center; flex-wrap: wrap; gap: 5px;
}
.agents-model-chips.is-scrollable {
  max-height: 184px; overflow-y: auto; align-content: flex-start; padding-right: 2px;
}
.agents-model-chip {
  font-size: 11px; padding: 2px 8px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-text); font-family: var(--fg-mono);
}
.agents-model-chip.is-default {
  border-color: color-mix(in srgb, var(--fg-accent) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 10%, var(--fg-surface));
  color: var(--fg-accent); font-weight: var(--fg-w-semibold);
}
.agents-model-grid {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px;
  max-height: 248px; overflow-y: auto; padding-right: 2px;
}
@media (max-width: 680px) {
  .agents-model-grid { grid-template-columns: minmax(0, 1fr); }
}
.agents-model-card {
  display: flex; align-items: center; gap: 4px; min-width: 0;
  border-radius: 8px; border: 1px solid var(--fg-border); background: var(--fg-surface);
  transition: border-color 130ms ease, background-color 130ms ease;
}
.agents-model-card:hover {
  border-color: color-mix(in srgb, var(--fg-accent) 44%, var(--fg-border));
}
.agents-model-card.is-checked {
  border-color: color-mix(in srgb, var(--fg-accent) 54%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 6%, var(--fg-surface));
}
.agents-model-card.is-default {
  border-color: color-mix(in srgb, var(--fg-warn) 58%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 7%, var(--fg-surface));
}
.agents-model-card-btn {
  flex: 1 1 auto; min-width: 0; display: flex; align-items: center; gap: 7px;
  padding: 6px 4px 6px 8px; border: 0; background: transparent; color: inherit;
  text-align: left; cursor: pointer;
}
.agents-check-box {
  width: 15px; height: 15px; border-radius: 4px; flex: none;
  border: 1.5px solid var(--fg-border-strong); background: var(--fg-surface);
  display: inline-flex; align-items: center; justify-content: center; color: transparent;
  transition: background-color 120ms ease, border-color 120ms ease, color 120ms ease;
}
.agents-model-card.is-checked .agents-check-box {
  border-color: var(--fg-accent); background: var(--fg-accent); color: var(--fg-accent-ink, #fff);
}
.agents-model-id {
  font-size: 11.5px; font-family: var(--fg-mono); color: var(--fg-text);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1 1 auto; min-width: 0;
}
.agents-model-src {
  font-size: 10px; padding: 1px 5px; border-radius: 999px; flex: none;
  border: 1px solid var(--fg-border); color: var(--fg-subtle); background: var(--fg-surface-2);
}
.agents-model-src.is-discovered {
  border-color: color-mix(in srgb, var(--fg-ok) 36%, var(--fg-border));
  color: var(--fg-ok);
}
.agents-model-src.is-configured {
  border-color: color-mix(in srgb, var(--fg-info) 36%, var(--fg-border));
  color: var(--fg-info);
}
.agents-star-btn {
  flex: none; width: 26px; height: 26px; margin-right: 3px; padding: 0;
  border: 0; border-radius: 6px; background: transparent;
  color: var(--fg-subtle); cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center;
  opacity: 0.45; transition: opacity 120ms ease, color 120ms ease, background-color 120ms ease;
}
.agents-model-card:hover .agents-star-btn,
.agents-star-btn.is-active {
  opacity: 1;
}
.agents-star-btn:hover {
  background: var(--fg-surface-2); color: var(--fg-warn);
}
.agents-star-btn.is-active {
  color: var(--fg-warn);
}
.agents-model-add-row {
  display: flex; align-items: center; gap: 6px;
}
.agents-model-add-row input {
  flex: 1 1 auto; min-width: 0;
}
.agents-model-add-row .btn {
  flex: none; white-space: nowrap;
}
.agents-hub-title .cockpit-help-tip {
  display: inline-flex; align-items: center; justify-content: center;
  width: 16px; height: 16px; border-radius: 999px;
  border: 1px solid var(--fg-border-strong); background: var(--fg-surface-2);
  color: var(--fg-subtle); font-size: 10.5px; font-weight: var(--fg-w-semibold);
  cursor: help; line-height: 1;
}
.agents-hub-title .cockpit-help-tip:hover {
  border-color: var(--fg-accent); color: var(--fg-accent);
}
.agents-test-bar {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
}
.agents-test-bar select {
  flex: 1 1 160px; min-width: 140px;
}
.agents-import-textarea {
  width: 100%; min-height: 100px; resize: vertical; box-sizing: border-box;
  font-family: var(--fg-mono); font-size: 11px;
}
.agents-file-hidden {
  position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none;
}
.agents-dev-details {
  font-size: var(--fg-fs-xs); color: var(--fg-muted); line-height: 1.5;
}
.agents-dev-details summary {
  cursor: pointer; font-weight: var(--fg-w-medium); color: var(--fg-subtle); user-select: none;
}
.agents-dev-details p {
  margin: 6px 0 0;
}
.agents-inline-switch {
  display: inline-flex; align-items: center; gap: 5px; font-size: var(--fg-fs-xs); color: var(--fg-muted);
}
.engine-empty-hint {
  padding: 9px 10px; border-radius: 9px; border: 1px dashed var(--fg-border-strong);
  background: var(--fg-surface-2); font-size: var(--fg-fs-xs); color: var(--fg-muted);
  line-height: 1.5;
}
.ts-stale-warn {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
  margin-top: 6px; padding: 5px 8px; border-radius: 7px; font-size: 11px;
  border: 1px solid color-mix(in srgb, var(--fg-warn) 44%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 9%, var(--fg-surface));
  color: var(--fg-warn);
}
`;

export interface RenderAgentsHubOpts {
  scope?: "dashboard";
  idPrefix: "d";
  engines: EngineSummaryPayload[];
  activeEngineId: string;
  selectedEngineId: string;
  filter: AgentsFilterMode;
  panelMode?: AgentsPanelMode;
  envAccordionOpen?: boolean;
  statusKnown: boolean;
  sidebarVisibility: SidebarEngineVisibility;
  codexModelOptions: { id: string; label: string }[];
  piAgent: PiAgentStatusPayload | null;
  piAgentLoading: boolean;
  piAgentBusy: boolean;
  piAgentError: string | null;
  globalRules: GlobalRulesPayload | null;
  globalRulesLoading: boolean;
  globalRulesBusy: boolean;
  globalRulesError: string | null;
  engineTesting: boolean;
  engineTestResult: EngineTestResultPayload | null;
  testModelDraft: string;
  modelDraft: AgentsModelCatalogDraft;
  quickAddState: AgentsQuickAddState;
  customEngineDraft: CustomEngineDraftState;
  importState: AgentsImportState;
  renderCodexRuntimeDetails: () => string;
  renderPiDetails: () => string;
}

function shortenPath(p: string | null | undefined): string {
  if (!p) return "—";
  return p.length > 48 ? `…${p.slice(-46)}` : p;
}

function helpTip(tip: string): string {
  return `<span class="cockpit-help-tip" tabindex="0" data-opt-tip="${escapeHtml(tip)}" aria-label="${escapeHtml(tip)}">?</span>`;
}

export function renderAgentsHubPage(opts: RenderAgentsHubOpts): string {
  const {
    idPrefix,
    engines,
    activeEngineId,
    selectedEngineId,
    filter,
    panelMode: explicitPanelMode,
    envAccordionOpen = false,
    statusKnown,
    sidebarVisibility,
    codexModelOptions,
    piAgentLoading,
    piAgentBusy,
    piAgentError,
    engineTesting,
    engineTestResult,
    testModelDraft,
    modelDraft,
    quickAddState,
    customEngineDraft,
    importState,
    renderCodexRuntimeDetails,
    renderPiDetails,
  } = opts;

  // Backward-compatible fallback if callers still pass legacy `.open` flags without `panelMode`.
  const panelMode: AgentsPanelMode =
    explicitPanelMode !== undefined
      ? explicitPanelMode
      : customEngineDraft.open
        ? "add_manual"
        : quickAddState.open
          ? "add_ai"
          : importState.open
            ? "import_export"
            : "none";

  const inputCls = "orch-input";
  const selectCls = "orch-select";
  const catalog = resolveEngineCatalog(engines, activeEngineId);
  const readyCount = catalog.filter((e) => e.ready && e.enabled).length;
  const customCount = catalog.filter((e) => !e.builtin).length;
  const filtered = catalog.filter((eng) => {
    if (filter === "ready") return eng.ready && eng.enabled;
    if (filter === "custom") return !eng.builtin;
    return true;
  });
  const selected =
    filtered.find((e) => e.id === selectedEngineId) ||
    catalog.find((e) => e.id === selectedEngineId) ||
    filtered[0] ||
    catalog[0];

  // Unified mutually-exclusive top sheet
  let sheetHtml = "";
  if (panelMode === "add_ai") {
    const hasDesc = Boolean(quickAddState.desc.trim());
    sheetHtml = `<section class="agents-sheet" aria-label="${escapeHtml(t("agentQuickAddTitle"))}">
      <div class="agents-sheet-head">
        <span class="agents-sheet-title">${ICONS.spark}<span>${escapeHtml(t("agentQuickAddTitle"))}</span></span>
        <button type="button" class="btn btn-subtle agents-sheet-close" data-agents-panel-close aria-label="${escapeHtml(t("engBtnCancel"))}">×</button>
      </div>
      <div class="agents-chip-row">
        <button type="button" class="btn btn-subtle" data-agents-quick-scan ${quickAddState.launching ? "disabled" : ""}>${ICONS.search}<span>${escapeHtml(t("agentQuickScanBtn"))}</span></button>
        <button type="button" class="agents-starter-chip" data-agent-quick-chip="aider">${escapeHtml(t("agentQuickChipAider"))}</button>
        <button type="button" class="agents-starter-chip" data-agent-quick-chip="custom">${escapeHtml(t("agentQuickChipCustom"))}</button>
      </div>
      <div class="agents-composer">
        <textarea
          id="${idPrefix}-agent-quick-desc"
          class="agents-composer-input"
          rows="2"
          aria-label="${escapeHtml(t("agentQuickAddDescLabel"))}"
          placeholder="${escapeHtml(t("agentQuickAddDescPh"))}"
        >${escapeHtml(quickAddState.desc)}</textarea>
        <div class="agents-composer-bar">
          <span class="agents-composer-hint">
            <span><kbd class="agents-composer-kbd">Ctrl+Enter</kbd> ${escapeHtml(t("agentQuickComposerSendHint"))}</span>
            <button type="button" class="tibo-link-btn" id="${idPrefix}-agent-quick-clear" data-agents-quick-clear ${hasDesc ? "" : "hidden"}>${escapeHtml(t("agentsModelClearAll"))}</button>
          </span>
          <div class="agents-hub-actions">
            <button type="button" class="btn btn-subtle" data-agents-quick-copy>${ICONS.copy}<span>${escapeHtml(t("agentQuickAddCopyBtn"))}</span></button>
            <button type="button" class="btn btn-primary" data-agents-quick-launch ${quickAddState.launching ? "disabled" : ""}>${ICONS.bolt}<span>${escapeHtml(quickAddState.launching ? t("agentQuickAddLaunchingBtn") : t("agentQuickAddLaunchBtn"))}</span></button>
          </div>
        </div>
      </div>
    </section>`;
  } else if (panelMode === "add_manual" && customEngineDraft.editingId) {
    sheetHtml = `<section class="agents-sheet" aria-label="${escapeHtml(t("engCreatorTitleEdit"))}">
      <div class="agents-sheet-head">
        <span class="agents-sheet-title">${ICONS.edit}<span>${escapeHtml(t("engCreatorTitleEdit"))}</span></span>
        <button type="button" class="btn btn-subtle agents-sheet-close" data-agents-panel-close aria-label="${escapeHtml(t("engBtnCancel"))}">×</button>
      </div>
      ${renderCustomEngineCreatorPanel({
        idPrefix,
        draft: { ...customEngineDraft, open: true },
        embedded: true,
      })}
    </section>`;
  } else if (panelMode === "import_export") {
    sheetHtml = `<section class="agents-sheet" aria-label="${escapeHtml(t("agentsImportTitle"))}">
      <div class="agents-sheet-head">
        <span class="agents-sheet-title">${ICONS.download}<span>${escapeHtml(t("agentsImportTitle"))}</span></span>
        <div class="agents-hub-actions">
          <button type="button" class="btn btn-subtle" data-agents-export ${importState.busy ? "disabled" : ""}>${ICONS.download}<span>${escapeHtml(t("agentsBtnExport"))}</span></button>
          <button type="button" class="btn btn-subtle agents-sheet-close" data-agents-panel-close aria-label="${escapeHtml(t("engBtnCancel"))}">×</button>
        </div>
      </div>
      ${importState.error ? `<div class="gr-err">${escapeHtml(importState.error)}</div>` : ""}
      <div class="engine-form-field">
        <label for="${idPrefix}-agents-import-json">${escapeHtml(t("agentsImportJsonLabel"))}</label>
        <textarea id="${idPrefix}-agents-import-json" class="${inputCls} agents-import-textarea" placeholder="${escapeHtml(t("agentsImportJsonPh"))}">${escapeHtml(importState.jsonText)}</textarea>
      </div>
      <div class="agents-topbar">
        <div class="agents-hub-actions">
          <input id="${idPrefix}-agents-import-file" class="agents-file-hidden" type="file" accept=".json,application/json" />
          <button type="button" class="btn btn-subtle" data-agents-import-pick-file>${escapeHtml(t("agentsImportFileBtn"))}</button>
          <div class="agents-filter-seg" role="group" aria-label="${escapeHtml(t("agentsImportConflictLabel"))}">
            <button type="button" class="agents-filter-btn ${importState.conflictPolicy === "skip" ? "is-active" : ""}" data-agents-import-conflict="skip">${escapeHtml(t("agentsImportConflictSkip"))}</button>
            <button type="button" class="agents-filter-btn ${importState.conflictPolicy === "overwrite" ? "is-active" : ""}" data-agents-import-conflict="overwrite">${escapeHtml(t("agentsImportConflictOverwrite"))}</button>
          </div>
        </div>
        <div class="agents-hub-actions">
          <button type="button" class="btn btn-subtle" data-agents-import-preview ${importState.busy ? "disabled" : ""}>${escapeHtml(t("agentsImportPreviewBtn"))}</button>
          <button type="button" class="btn btn-primary" data-agents-import-apply ${importState.busy || !importState.preview ? "disabled" : ""}>${escapeHtml(t("agentsImportConfirmBtn"))}</button>
        </div>
      </div>
      ${
        importState.preview
          ? `<div class="engine-test-box is-ok">
              <div>${escapeHtml(
                t("agentsImportPreviewSummary", {
                  create: importState.preview.to_create.length,
                  overwrite: importState.preview.to_overwrite.length,
                  skip: importState.preview.to_skip.length,
                  builtins: importState.preview.builtin_overrides.length,
                }),
              )}</div>
              ${importState.preview.to_create.length ? `<div class="mono">+ ${escapeHtml(importState.preview.to_create.join(", "))}</div>` : ""}
              ${importState.preview.to_overwrite.length ? `<div class="mono">~ ${escapeHtml(importState.preview.to_overwrite.join(", "))}</div>` : ""}
              ${(importState.preview.warnings || []).map((w) => `<div>${escapeHtml(w)}</div>`).join("")}
            </div>`
          : ""
      }
      ${
        importState.exportJson
          ? `<div class="agents-section">
              <div class="agents-subbox-head">
                <span class="agents-subbox-title">${escapeHtml(t("agentsBtnExport"))}</span>
                <div class="agents-hub-actions">
                  <button type="button" class="btn btn-subtle" data-agents-export-copy>${ICONS.copy}<span>${escapeHtml(t("agentsImportCopyExportBtn"))}</span></button>
                  <button type="button" class="btn btn-subtle" data-agents-export-download>${ICONS.download}<span>${escapeHtml(t("agentsImportDownloadBtn"))}</span></button>
                </div>
              </div>
              <textarea class="${inputCls} agents-import-textarea" readonly>${escapeHtml(importState.exportJson)}</textarea>
            </div>`
          : ""
      }
      <details class="agents-dev-details">
        <summary>${escapeHtml(t("agentsDevContractTitle"))}</summary>
        <p>${escapeHtml(t("agentsDevContractBody"))} ${escapeHtml(t("agentsImportSafetyNote"))}</p>
      </details>
    </section>`;
  }

  const visibleCount = catalog.filter((e) => isEngineVisibleInSidebar(e.id, sidebarVisibility)).length;

  const listHtml = filtered.length
    ? filtered
        .map((eng) => {
          const label = getLang() === "zh" ? eng.name_zh || eng.name : eng.name;
          const isSelected = Boolean(selected && eng.id === selected.id);
          const isActive = eng.id === activeEngineId;
          const isCodexPool = eng.account_policy === "codex_pool";
          const modelCount = isCodexPool
            ? codexModelOptions.length
            : Array.isArray(eng.models)
              ? eng.models.length
              : 0;
          const iconStatus: AgentIconStatus = !statusKnown
            ? "unknown"
            : !eng.enabled
              ? "disabled"
              : eng.ready
                ? "ready"
                : "missing";
          const statusWord = !eng.enabled
            ? t("agentsDisabledBadge")
            : !statusKnown
              ? "…"
              : eng.ready
                ? t("agentsListReady")
                : t("agentsListMissing");
          const inSidebar = isEngineVisibleInSidebar(eng.id, sidebarVisibility);
          return `<div class="agents-list-item ${isSelected ? "is-selected" : ""} ${!eng.enabled ? "is-disabled" : ""}">
            <button type="button" class="agents-list-select" data-agent-select="${escapeHtml(eng.id)}">
              ${renderAgentIcon(eng.id, { size: "md", framed: true, status: iconStatus, label })}
              <div class="agents-list-body">
                <div class="agents-list-row">
                  <span class="agents-list-name">${escapeHtml(label)}</span>
                  ${isActive ? `<span class="pill pill-ok">${escapeHtml(t("agentsIsDefaultBadge"))}</span>` : ""}
                  ${!eng.builtin ? `<span class="engine-custom-tag">${escapeHtml(t("engCustomTag"))}</span>` : ""}
                </div>
                <div class="agents-list-meta">
                  <span>${escapeHtml(statusWord)}</span>
                  <span>·</span>
                  <span>${escapeHtml(t("agentsModelsCount", { n: modelCount }))}</span>
                  ${isCodexPool ? `<span>·</span><span>${escapeHtml(t("agentsAuthPoolShort"))}</span>` : ""}
                </div>
              </div>
            </button>
            <button
              type="button"
              class="agents-vis-pill ${inSidebar ? "is-shown" : ""}"
              role="switch"
              aria-checked="${inSidebar}"
              data-agent-sidebar-toggle="${escapeHtml(eng.id)}"
              data-opt-tip="${escapeHtml(inSidebar ? t("agentsSidebarVisOnTip") : t("agentsSidebarVisOffTip"))}"
            >${inSidebar ? ICONS.eye : ICONS.eyeOff}<span>${escapeHtml(t("agentsSidebarVisToggle"))}</span></button>
          </div>`;
        })
        .join("")
    : `<div class="engine-empty-hint">${escapeHtml(t("agentsFilterCustom"))} (0)</div>`;

  let detailHtml = "";
  if (selected) {
    const label = getLang() === "zh" ? selected.name_zh || selected.name : selected.name;
    const selectedIconStatus: AgentIconStatus = !statusKnown
      ? "unknown"
      : !selected.enabled
        ? "disabled"
        : selected.ready
          ? "ready"
          : "missing";
    const selectedIconHtml = renderAgentIcon(selected.id, {
      size: "lg",
      framed: true,
      status: selectedIconStatus,
      label,
    });
    const isCodexPool = selected.account_policy === "codex_pool";
    const isActiveEngine = selected.id === activeEngineId;
    const effModels = isCodexPool
      ? codexModelOptions.map((m) => m.id)
      : Array.isArray(selected.models)
        ? selected.models
        : [];
    const caps = selected.capabilities;
    const capTags: string[] = [];
    if (caps?.read_only) capTags.push(t("engCapReadOnly"));
    if (caps?.workspace_write) capTags.push(t("engCapWrite"));
    if (caps?.streaming) capTags.push(t("engCapStream"));
    if (caps?.resume) capTags.push(t("engCapResume"));
    if (caps?.model_selection) capTags.push(t("engCapModel"));
    if (caps?.reasoning_effort) capTags.push(t("engCapEffort"));
    if (!capTags.length) capTags.push(t("engCapNone"));

    const authTip = isCodexPool ? t("agentsAuthPoolNote") : t("agentsAuthIndepNote", { name: label });
    const authPillHtml = `<span class="pill ${isCodexPool ? "pill-info" : ""}" data-opt-tip="${escapeHtml(authTip)}">${escapeHtml(isCodexPool ? t("agentsAuthPoolShort") : t("agentsAuthIndepShort"))}</span>`;

    const setDefaultBtnHtml = isActiveEngine
      ? `<span class="pill pill-ok">${ICONS.check}<span>${escapeHtml(t("agentsIsDefaultBadge"))}</span></span>`
      : `<button type="button" class="btn btn-subtle" data-agent-set-default="${escapeHtml(selected.id)}" ${!selected.enabled || piAgentBusy ? "disabled" : ""}>${escapeHtml(t("agentsSetDefaultBtn"))}</button>`;

    const modelChipsHtml = effModels.length
      ? `<div class="agents-model-chips">${effModels
          .slice(0, 32)
          .map(
            (m) =>
              `<span class="agents-model-chip ${m === selected.default_model ? "is-default" : ""}">${escapeHtml(m)}</span>`,
          )
          .join("")}</div>`
      : `<p class="cockpit-micro-desc">${escapeHtml(t("engModelCliDefault"))}</p>`;

    if (selected.id === "codex" || selected.id === "pi") {
      const customProviders = Array.isArray(selected.custom_providers) ? selected.custom_providers : [];
      const customModels = Array.isArray(selected.custom_models) ? selected.custom_models : [];
      const configuredCustomSet = new Set(Array.isArray(selected.configured_models) ? selected.configured_models : []);
      const isDiscovering = modelDraft.engineId === selected.id && modelDraft.discovering;
      const customDisabled = piAgentLoading || piAgentBusy || isDiscovering ? "disabled" : "";
      const providersHtml = customProviders.length
        ? `<div class="agents-model-chips">
            <span class="cockpit-micro-desc" style="margin:0 4px 0 0;">${escapeHtml(t("agentsCustomApiProvidersLabel"))}:</span>
            ${customProviders
              .map(
                (p) =>
                  `<span class="pill pill-ok mono" title="${escapeHtml(p.base_url || p.wire_api || p.id)}">${escapeHtml(p.id)}</span>`,
              )
              .join("")}
          </div>`
        : "";
      const customChipsHtml = customModels.length
        ? `<div class="agents-model-chips is-scrollable">${customModels
            .map((m) => {
              const removable = configuredCustomSet.has(m);
              return `<span class="agents-model-chip is-default">
                <span>${escapeHtml(m)}</span>
                ${
                  removable
                    ? `<button type="button" class="tibo-link-btn" style="margin-left:4px;" data-agent-custom-model-remove="${escapeHtml(`${selected.id}|${m}`)}" aria-label="Remove" ${customDisabled}>×</button>`
                    : ""
                }
              </span>`;
            })
            .join("")}</div>`
        : `<p class="cockpit-micro-desc">${escapeHtml(t("agentsCustomApiEmpty"))}</p>`;

      detailHtml = `<div class="agents-detail-card">
        <div class="agents-detail-head">
          <div class="agents-detail-title">
            ${selectedIconHtml}
            <span>${escapeHtml(label)}</span>
            ${authPillHtml}
          </div>
          <div class="agents-hub-actions">${setDefaultBtnHtml}</div>
        </div>
        ${selected.id === "codex" ? renderCodexRuntimeDetails() : renderPiDetails()}
        <div class="agents-section">
          <div class="agents-subbox-head">
            <span class="agents-subbox-title">${escapeHtml(t("stageModelsGroupPool"))}</span>
            <span class="pill mono">${escapeHtml(t("agentsModelsCount", { n: effModels.length }))}</span>
          </div>
          ${modelChipsHtml}
        </div>
        <div class="agents-section">
          <div class="agents-subbox-head">
            <div class="agents-hub-actions">
              <span class="agents-subbox-title">${escapeHtml(t("agentsCustomApiTitle"))}</span>
              <span class="pill pill-ok mono">${escapeHtml(t("agentsModelsCount", { n: customModels.length }))}</span>
            </div>
            <div class="agents-hub-actions">
              <button type="button" class="btn btn-subtle ${isDiscovering ? "is-spinning" : ""}" data-agent-discover-models="${escapeHtml(selected.id)}" ${customDisabled}>${ICONS.refresh}<span>${escapeHtml(isDiscovering ? t("agentsBtnDiscovering") : t("agentsBtnDiscoverModels"))}</span></button>
            </div>
          </div>
          <p class="cockpit-micro-desc">${escapeHtml(selected.id === "codex" ? t("agentsCustomApiHintCodex") : t("agentsCustomApiHintPi"))}</p>
          ${providersHtml}
          ${customChipsHtml}
          <div class="agents-model-add-row">
            <input id="${idPrefix}-agent-custom-model-input" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("agentsCustomApiAddPh"))}" />
            <button type="button" class="btn btn-subtle" data-agent-custom-model-add="${escapeHtml(selected.id)}" ${customDisabled}>${escapeHtml(t("agentsModelAddManualBtn"))}</button>
          </div>
        </div>
      </div>`;
    } else {
      const runtimeText = selected.installed
        ? selected.version
          ? selected.version
          : t("piShellReady")
        : t("piSourceNone");
      const authText =
        (getLang() === "zh" ? selected.auth_hint_zh : selected.auth_hint) || t("engAuthIndependentBadge");
      const errMsg = piAgentError || selected.error;
      const activeDraft = modelDraft.engineId === selected.id ? modelDraft : modelDraftFromEngine(selected);
      const disabledAttr = piAgentLoading || piAgentBusy || engineTesting || activeDraft.discovering ? "disabled" : "";
      const candidates = getDraftCandidateModels(activeDraft);
      const effectiveSelected = getEffectiveDraftSelectedModels(activeDraft);
      const selectedSet = new Set(effectiveSelected);
      const discoveredSet = new Set(activeDraft.discoveredModels);
      const configuredSet = new Set(activeDraft.configuredModels);
      const searchQ = activeDraft.searchQuery.trim().toLowerCase();
      const visibleCandidates = searchQ
        ? candidates.filter((m) => m.toLowerCase().includes(searchQ))
        : candidates;
      const showSearch = candidates.length > 6 || searchQ.length > 0;

      const saveStateBadge = activeDraft.saving
        ? `<span class="pill pill-info">${escapeHtml(t("agentsModelSavingBadge"))}</span>`
        : activeDraft.savedPulse
          ? `<span class="pill pill-ok">${escapeHtml(t("agentsModelSavedBadge"))}</span>`
          : "";

      const modelGridHtml = visibleCandidates.length
        ? `<div class="agents-model-grid" role="group" aria-label="${escapeHtml(t("agentsConnectedModelsTitle"))}">
            ${visibleCandidates
              .map((m) => {
                const checked = selectedSet.has(m);
                const isDef = checked && m === activeDraft.defaultModel;
                const srcLabel = discoveredSet.has(m)
                  ? t("agentsModelSourceDiscovered")
                  : configuredSet.has(m)
                    ? t("agentsModelSourceConfigured")
                    : t("agentsModelSourcePreset");
                const srcCls = discoveredSet.has(m)
                  ? "is-discovered"
                  : configuredSet.has(m)
                    ? "is-configured"
                    : "";
                return `<div class="agents-model-card ${checked ? "is-checked" : ""} ${isDef ? "is-default" : ""}">
                  <button
                    type="button"
                    class="agents-model-card-btn"
                    data-agent-model-toggle="${escapeHtml(m)}"
                    aria-pressed="${checked}"
                    ${disabledAttr}
                  >
                    <span class="agents-check-box" aria-hidden="true">${checked ? ICONS.check : ""}</span>
                    <span class="agents-model-id" title="${escapeHtml(m)}">${escapeHtml(m)}</span>
                    <span class="agents-model-src ${srcCls}">${escapeHtml(srcLabel)}</span>
                  </button>
                  <button
                    type="button"
                    class="agents-star-btn ${isDef ? "is-active" : ""}"
                    data-agent-model-default="${escapeHtml(m)}"
                    aria-pressed="${isDef}"
                    data-opt-tip="${escapeHtml(isDef ? t("agentsModelUnsetDefaultTip") : t("agentsModelSetDefaultTip"))}"
                    ${disabledAttr}
                  >${isDef ? ICONS.starFill : ICONS.star}</button>
                </div>`;
              })
              .join("")}
          </div>`
        : searchQ
          ? `<p class="cockpit-micro-desc">${escapeHtml(t("agentsModelSearchEmpty", { q: activeDraft.searchQuery.trim() }))}</p>`
          : `<p class="cockpit-micro-desc">${escapeHtml(t("engModelCliDefault"))}</p>`;

      const matchedTest = engineTestResult && engineTestResult.engine_id === selected.id ? engineTestResult : null;
      const testHtml = matchedTest
        ? `<div class="engine-test-box ${matchedTest.ok ? "is-ok" : "is-err"}">
            <div>${escapeHtml(
              matchedTest.ok
                ? matchedTest.mode === "smoke_prompt"
                  ? t("engTestOkSmoke", { ms: matchedTest.duration_ms ?? 0 })
                  : t("engTestOkProbe", { ms: matchedTest.duration_ms ?? 0 })
                : t("engTestFailed", { msg: matchedTest.error || "error" }),
            )}</div>
            ${matchedTest.confirmed_model ? `<div class="mono">${escapeHtml(t("agentsConfirmedModel", { model: matchedTest.confirmed_model }))}</div>` : ""}
            ${matchedTest.output_preview ? `<div class="mono">${escapeHtml(matchedTest.output_preview)}</div>` : ""}
          </div>`
        : "";

      const testModelOptions = [
        `<option value="">${escapeHtml(t("agentsTestModelDefault"))}</option>`,
        ...effModels.map(
          (m) => `<option value="${escapeHtml(m)}" ${m === testModelDraft ? "selected" : ""}>${escapeHtml(m)}</option>`,
        ),
      ].join("");

      const customActionControls = !selected.builtin
        ? `<span class="agents-inline-switch">
            <button type="button" class="agy-switch" role="switch" aria-checked="${selected.enabled}" aria-label="${escapeHtml(t("agentsEnabledLabel"))}" data-engine-toggle-enabled="${escapeHtml(selected.id)}" ${disabledAttr}><span class="agy-switch-thumb"></span></button>
          </span>
          <button type="button" class="btn btn-subtle" data-engine-edit="${escapeHtml(selected.id)}" ${disabledAttr}>${escapeHtml(t("engBtnEdit"))}</button>
          <button type="button" class="btn btn-danger" data-engine-delete="${escapeHtml(selected.id)}" ${disabledAttr}>${escapeHtml(t("engBtnDelete"))}</button>`
        : "";

      detailHtml = `<div class="agents-detail-card">
        <div class="agents-detail-head">
          <div class="agents-detail-title">
            ${selectedIconHtml}
            <span>${escapeHtml(label)}</span>
            ${renderExternalEngineStatusPill(selected, piAgentLoading && !statusKnown)}
            ${authPillHtml}
          </div>
          <div class="agents-hub-actions">
            ${setDefaultBtnHtml}
            ${customActionControls}
          </div>
        </div>
        ${errMsg ? `<div class="gr-err">${escapeHtml(errMsg)}</div>` : ""}
        ${!selected.builtin && !selected.enabled ? `<p class="cockpit-micro-desc">${escapeHtml(t("agentsEnableHint"))}</p>` : ""}

        <div class="agents-section">
          <div class="agents-subbox-head">
            <div class="agents-hub-actions">
              <span class="agents-subbox-title">${escapeHtml(t("agentsConnectedModelsTitle"))}</span>
              <span class="pill mono">${escapeHtml(t("agentsModelSelectedStats", { selected: effectiveSelected.length, total: candidates.length }))}</span>
              ${saveStateBadge}
            </div>
            <div class="agents-hub-actions">
              ${
                selected.supports_model_discovery !== false
                  ? `<button type="button" class="btn btn-subtle ${activeDraft.discovering ? "is-spinning" : ""}" data-agent-discover-models="${escapeHtml(selected.id)}" ${disabledAttr}>${ICONS.refresh}<span>${escapeHtml(activeDraft.discovering ? t("agentsBtnDiscovering") : t("agentsBtnDiscoverModels"))}</span></button>`
                  : ""
              }
            </div>
          </div>
          <div class="agents-model-controls">
            <label class="agents-switch-label" data-opt-tip="${escapeHtml(t("agentsModelAutoIncludeLabel"))}">
              <button type="button" class="agy-switch" role="switch" aria-checked="${activeDraft.mode === "auto"}" data-agent-models-auto-toggle ${disabledAttr}><span class="agy-switch-thumb"></span></button>
              <span>${escapeHtml(t("agentsModelAutoShort"))}</span>
            </label>
            ${
              candidates.length
                ? `<div class="agents-hub-actions">
                    <button type="button" class="tibo-link-btn" data-agent-models-select="all" ${disabledAttr}>${escapeHtml(t("agentsModelSelectAll"))}</button>
                    ${
                      activeDraft.discoveredModels.length
                        ? `<button type="button" class="tibo-link-btn" data-agent-models-select="discovered" ${disabledAttr}>${escapeHtml(t("agentsModelSelectDiscovered"))}</button>`
                        : ""
                    }
                    <button type="button" class="tibo-link-btn" data-agent-models-select="none" ${disabledAttr}>${escapeHtml(t("agentsModelClearAll"))}</button>
                  </div>`
                : ""
            }
          </div>
          ${
            showSearch
              ? `<div class="agents-search-wrap">
                  <span class="agents-search-icon">${ICONS.search}</span>
                  <input id="${idPrefix}-agent-model-search" class="${inputCls} mono agents-search-input" type="text" placeholder="${escapeHtml(t("agentsModelSearchPh"))}" value="${escapeHtml(activeDraft.searchQuery)}" />
                  ${activeDraft.searchQuery ? `<button type="button" class="agents-search-clear" data-agent-model-search-clear aria-label="Clear">×</button>` : ""}
                </div>`
              : ""
          }
          ${modelGridHtml}
          <div class="agents-model-add-row">
            <input id="${idPrefix}-agent-model-manual-input" class="${inputCls} mono" type="text" placeholder="${escapeHtml(t("agentsModelAddManualPh"))}" value="${escapeHtml(activeDraft.manualInput)}" />
            <button type="button" class="btn btn-subtle" data-agent-model-add="${escapeHtml(selected.id)}" ${disabledAttr}>${escapeHtml(t("agentsModelAddManualBtn"))}</button>
          </div>
          ${
            activeDraft.saveError
              ? `<div class="fg-sticky-bar">
                  <span class="fg-sticky-label">${escapeHtml(activeDraft.saveError)}</span>
                  <div class="fg-sticky-actions">
                    <button type="button" class="btn btn-primary" data-agent-save-models="${escapeHtml(selected.id)}" ${activeDraft.saving ? "disabled" : ""}>${escapeHtml(t("agentsModelSaveRetryBtn"))}</button>
                  </div>
                </div>`
              : ""
          }
        </div>

        <div class="agents-section">
          <div class="agents-test-bar">
            ${
              caps?.model_selection
                ? `<select id="${idPrefix}-agent-test-model" class="${selectCls} fg-select-styled mono" aria-label="${escapeHtml(t("agentsTestModelLabel"))}">${testModelOptions}</select>`
                : ""
            }
            <button type="button" class="btn btn-subtle" data-engine-action="test_probe" data-engine-id="${escapeHtml(selected.id)}" ${disabledAttr}>${ICONS.refresh}<span>${escapeHtml(engineTesting ? t("engBtnTesting") : t("agentsBtnTestConn"))}</span></button>
            ${
              selected.ready && caps?.read_only
                ? `<button type="button" class="btn btn-primary" data-engine-action="test_smoke" data-engine-id="${escapeHtml(selected.id)}" data-opt-tip="${escapeHtml(t("engBtnTestSmokeTip"))}" ${disabledAttr}>${ICONS.bolt}<span>${escapeHtml(engineTesting ? t("engBtnTesting") : t("engBtnTestSmoke"))}</span></button>`
                : ""
            }
          </div>
          ${testHtml}
        </div>

        <section class="fg-accordion ${envAccordionOpen ? "is-open" : ""}">
          <div class="fg-acc-head">
            <div class="fg-acc-head-left">
              <span class="fg-acc-title">${escapeHtml(t("agentsEnvAccordionTitle"))}</span>
              <span class="pill mono">${escapeHtml(shortenPath(selected.executable))}</span>
              <span class="pill">${escapeHtml(t("agentsCapsCount", { n: capTags.length }))}</span>
            </div>
            <div class="fg-acc-head-right">
              <button type="button" class="agy-adv-btn ${envAccordionOpen ? "is-open" : ""}" data-agents-env-toggle aria-expanded="${envAccordionOpen}">
                <span>${escapeHtml(envAccordionOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
                <span aria-hidden="true">${envAccordionOpen ? "▴" : "▾"}</span>
              </button>
            </div>
          </div>
          ${
            envAccordionOpen
              ? `<div class="fg-acc-body">
                  <div class="pi-kv-grid">
                    <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("engRuntimeLabel"))}</span><span class="pi-kv-v mono">${escapeHtml(runtimeText)}</span></div>
                    <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("engPathLabel"))}</span><span class="pi-kv-v mono" title="${escapeHtml(selected.executable || "")}">${escapeHtml(shortenPath(selected.executable))}</span></div>
                    <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("engAuthLabel"))}</span><span class="pi-kv-v">${escapeHtml(authText)}</span></div>
                    <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("engModelLabel"))}</span><span class="pi-kv-v mono">${escapeHtml(activeDraft.defaultModel || t("engModelCliDefault"))}</span></div>
                  </div>
                  <div class="engine-cap-row">
                    ${capTags.map((lbl) => `<span class="pill">${escapeHtml(lbl)}</span>`).join("")}
                  </div>
                  <div class="agents-sheet-foot">
                    <button type="button" class="btn btn-subtle" data-engine-action="probe" data-engine-id="${escapeHtml(selected.id)}" ${disabledAttr}>${ICONS.refresh}<span>${escapeHtml(t("engBtnProbe"))}</span></button>
                  </div>
                </div>`
              : ""
          }
        </section>
      </div>`;
    }
  }

  return `<div class="agents-hub">
    <div class="agents-topbar">
      <div class="agents-topbar-left">
        <span class="agents-hub-title">${ICONS.chip}<span>${escapeHtml(t("agentsHubTitle"))}</span>${helpTip(t("agentsHubSub"))}</span>
        <div class="agents-filter-seg" role="tablist" aria-label="${escapeHtml(t("tabAgents"))}">
          <button type="button" class="agents-filter-btn ${filter === "all" ? "is-active" : ""}" data-agents-filter="all">${escapeHtml(t("agentsFilterAll"))} (${catalog.length})</button>
          <button type="button" class="agents-filter-btn ${filter === "ready" ? "is-active" : ""}" data-agents-filter="ready">${escapeHtml(t("agentsFilterReady"))} (${readyCount})</button>
          <button type="button" class="agents-filter-btn ${filter === "custom" ? "is-active" : ""}" data-agents-filter="custom">${escapeHtml(t("agentsFilterCustom"))} (${customCount})</button>
        </div>
      </div>
      <div class="agents-hub-actions">
        <button type="button" class="btn btn-primary" data-agents-panel-open="add_ai">${ICONS.spark}<span>${escapeHtml(t("engAddBtn"))}</span></button>
        <button type="button" class="btn btn-subtle" data-agents-panel-open="import_export">${escapeHtml(t("agentsBtnImportExport"))}</button>
        <button type="button" class="btn btn-subtle agents-icon-btn ${piAgentLoading ? "is-spinning" : ""}" data-pi-action="refresh" aria-label="${escapeHtml(t("agentsBtnRefreshAll"))}" data-opt-tip="${escapeHtml(t("agentsBtnRefreshAll"))}" ${piAgentLoading ? "disabled" : ""}>${ICONS.refresh}</button>
      </div>
    </div>
    ${sheetHtml}
    <div class="agents-workspace">
      <div class="agents-list-col">
        <div class="agents-vis-bar">
          <span class="agents-vis-bar-title">${escapeHtml(t("agentsSidebarVisTitle"))} (${visibleCount}/${catalog.length})</span>
          <div class="agents-hub-actions">
            <button type="button" class="tibo-link-btn" data-agents-vis-all>${escapeHtml(t("agentsSidebarVisAllBtn"))}</button>
            <button type="button" class="tibo-link-btn" data-agents-vis-ready>${escapeHtml(t("agentsSidebarVisReadyBtn"))}</button>
          </div>
        </div>
        <div class="agents-list">${listHtml}</div>
      </div>
      <div class="agents-detail">${detailHtml}</div>
    </div>
  </div>`;
}
