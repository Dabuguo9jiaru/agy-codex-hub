import { getLang, t } from "./i18n.js";
import { ICONS, renderAgentIcon } from "./icons.js";
import { renderHelpTip } from "./popover-ui.js";
import { AGENTS_HUB_STYLES } from "./agents-ui.js";
import {
  ENGINE_UI_STYLES,
  renderEngineBadge,
  renderEngineSelectorGrid,
  renderExternalEngineStatusPill,
  resolveEngineCatalog,
  resolveSidebarEngineCatalog,
  type CustomEngineDraftState,
} from "./engine-ui.js";
import {
  DEFAULT_CODEX_FALLBACK_MODEL,
  engineDisplayLabel,
  engineShortBadgeLabel,
  escapeHtml,
  isAnyStageCodexPool,
  isCustomProviderModel,
  isIndependentEngine,
  normalizeAutonomyLevel,
  normalizeCollaborationIntensity,
  normalizeDefaultProfile,
  normalizeExecutionEngine,
  normalizeExhaustedBehavior,
  normalizeProfileModelOverrides,
  normalizeQuotaElasticity,
  normalizeStageBindings,
  type AutonomyLevel,
  type CollaborationIntensity,
  type DomainProfilePayload,
  type ElasticityMode,
  type EngineSummaryPayload,
  type EngineTestResultPayload,
  type ExecutionEngine,
  type GlobalRuleTargetPayload,
  type GlobalRulesPayload,
  type PiAgentStatusPayload,
  type ProfileModelOverrideEntry,
  type QuotaPayload,
  type StageKey,
  type TelemetrySnapshot,
  type TwoStageWorkflowPayload,
  type UserPrefsPayload,
} from "./shared.js";

export type SmartPresetId = "balanced" | "saver" | "deep" | "autopilot";
export type ProfileCreatorTemplateStyle = "template_edit" | "distill_custom";

export interface SmartPresetDef {
  id: SmartPresetId;
  labelKey: "presetBalanced" | "presetSaver" | "presetDeep" | "presetAutopilot";
  tipKey: "presetBalancedTip" | "presetSaverTip" | "presetDeepTip" | "presetAutopilotTip";
  tone: "ok" | "info" | "accent" | "violet";
  patch: {
    default_profile: string;
    collaboration_intensity: CollaborationIntensity;
    default_autonomy: AutonomyLevel;
    quota_elasticity: { enabled: boolean; mode: ElasticityMode };
  };
}

export const SMART_PRESETS: readonly SmartPresetDef[] = [
  {
    id: "balanced",
    labelKey: "presetBalanced",
    tipKey: "presetBalancedTip",
    tone: "ok",
    patch: {
      default_profile: "auto",
      collaboration_intensity: "standard",
      default_autonomy: "checkpoint",
      quota_elasticity: { enabled: false, mode: "balanced" },
    },
  },
  {
    id: "saver",
    labelKey: "presetSaver",
    tipKey: "presetSaverTip",
    tone: "info",
    patch: {
      default_profile: "auto",
      collaboration_intensity: "light",
      default_autonomy: "checkpoint",
      quota_elasticity: { enabled: true, mode: "conservative" },
    },
  },
  {
    id: "deep",
    labelKey: "presetDeep",
    tipKey: "presetDeepTip",
    tone: "accent",
    patch: {
      default_profile: "auto",
      collaboration_intensity: "strict",
      default_autonomy: "checkpoint",
      quota_elasticity: { enabled: false, mode: "aggressive" },
    },
  },
  {
    id: "autopilot",
    labelKey: "presetAutopilot",
    tipKey: "presetAutopilotTip",
    tone: "violet",
    patch: {
      default_profile: "auto",
      collaboration_intensity: "standard",
      default_autonomy: "autopilot",
      quota_elasticity: { enabled: false, mode: "balanced" },
    },
  },
];

export const FALLBACK_TWO_STAGE: TwoStageWorkflowPayload = {
  design: {
    title_zh: "设计与架构",
    title_en: "Design & Architecture",
    draft_task_zh: "架构初稿定稿与全局整合",
    draft_task_en: "Architecture Draft, Spec Lock & Integration",
    agy_model: "Gemini Neon (High)",
    audit_task_zh: "只读审核设计漏洞",
    audit_task_en: "Read-Only Design Audit",
    codex_model: "gpt-6.3-astra",
    codex_effort: "high",
  },
  delivery: {
    title_zh: "核心开发与验收",
    title_en: "Development & Verification",
    develop_title_zh: "核心开发",
    develop_title_en: "Core Development",
    verify_title_zh: "验收与审查",
    verify_title_en: "Verification & Review",
    execute_task_zh: "受定稿约束核心编码",
    execute_task_en: "Spec-Constrained Core Implementation",
    execute_owner: "codex",
    codex_model: "gpt-6.3-astra",
    codex_effort: "high",
    review_task_zh: "双路并行全局验收",
    review_task_en: "Dual-Track Global Verification",
    review_agy_model: "Gemini Neon (High)",
    review_codex_model: "gpt-6.3-astra",
    review_codex_effort: "xhigh",
    non_blocking_pass: true,
  },
};

export function parseAgyRecommendation(agyModel?: string | null): {
  raw: string;
  model: string;
  effort: string;
  hasExplicitEffort: boolean;
} {
  const raw = (agyModel || "Gemini Neon (High)").trim() || "Gemini Neon (High)";
  const m = raw.match(/^(.*?)\s*\((High|Medium|Low|XHigh|Max|Minimal)\)\s*$/i);
  if (m) {
    const rawEff = m[2].toLowerCase();
    const effort = rawEff === "xhigh" ? "XHigh" : rawEff.charAt(0).toUpperCase() + rawEff.slice(1);
    return { raw, model: m[1].trim(), effort, hasExplicitEffort: true };
  }
  return { raw, model: raw, effort: "High", hasExplicitEffort: false };
}

export function resolveEffectiveTwoStage(
  profile: DomainProfilePayload | null | undefined,
  override?: ProfileModelOverrideEntry | null,
): TwoStageWorkflowPayload {
  const base = profile?.two_stage_workflow || FALLBACK_TWO_STAGE;
  const ov = override || {};
  return {
    design: {
      ...base.design,
      agy_model: ov.design_agy_model || base.design.agy_model,
      codex_model: ov.design_codex_model || base.design.codex_model,
      codex_effort: ov.design_codex_effort || base.design.codex_effort,
    },
    delivery: {
      ...base.delivery,
      codex_model: ov.execute_codex_model || base.delivery.codex_model,
      codex_effort: ov.execute_codex_effort || base.delivery.codex_effort,
      review_agy_model: ov.review_agy_model || base.delivery.review_agy_model,
      review_codex_model: ov.review_codex_model || base.delivery.review_codex_model,
      review_codex_effort: ov.review_codex_effort || base.delivery.review_codex_effort,
    },
    anti_bloat_directive: base.anti_bloat_directive,
    review_gate_directive: base.review_gate_directive,
  };
}

export function detectActivePreset(prefs: UserPrefsPayload): SmartPresetId | null {
  const prof = normalizeDefaultProfile(prefs.default_profile);
  const intensity = normalizeCollaborationIntensity(prefs.collaboration_intensity);
  const auto = normalizeAutonomyLevel(prefs.default_autonomy);
  const el = normalizeQuotaElasticity(prefs.quota_elasticity);
  for (const p of SMART_PRESETS) {
    if (
      prof === p.patch.default_profile &&
      intensity === p.patch.collaboration_intensity &&
      auto === p.patch.default_autonomy &&
      el.enabled === p.patch.quota_elasticity.enabled &&
      el.mode === p.patch.quota_elasticity.mode
    ) {
      return p.id;
    }
  }
  return null;
}

export interface QuotaWatermarkInfo {
  zone: "green" | "amber" | "red";
  label: string;
  codex5h: number | null;
  codex7d: number | null;
}

export function computeQuotaWatermark(
  quota: QuotaPayload | null | undefined,
  guardPct = 5,
): QuotaWatermarkInfo {
  const c5 = typeof quota?.primary?.remaining_percent === "number" ? quota.primary.remaining_percent : null;
  const c7 = typeof quota?.secondary?.remaining_percent === "number" ? quota.secondary.remaining_percent : null;
  const minVal = [c5, c7].filter((v): v is number => typeof v === "number");
  const lowest = minVal.length ? Math.min(...minVal) : 100;
  if (quota?.quota_guard?.paused || lowest <= Math.max(15, guardPct + 5)) {
    return { zone: "red", label: t("intelWatermarkRed"), codex5h: c5, codex7d: c7 };
  }
  if (lowest <= 45) {
    return { zone: "amber", label: t("intelWatermarkAmber"), codex5h: c5, codex7d: c7 };
  }
  return { zone: "green", label: t("intelWatermarkGreen"), codex5h: c5, codex7d: c7 };
}

export const helpTip = renderHelpTip;

export function profileDisplayLabel(
  id: string,
  profileObj?: DomainProfilePayload | null,
  includeStar = false,
): string {
  const key = (id || "").trim();
  if (key === "auto") return t("sbProfileAuto");
  if (key === "none") return t("sbProfileNone");
  switch (key) {
    case "software_engineering":
      return t("sbProfileSoftwareEngineering");
    case "deep_debugging":
      return t("sbProfileDeepDebugging");
    case "research_writing":
      return t("sbProfileResearchWriting");
    case "data_ai_automation":
      return t("sbProfileDataAiAutomation");
    case "security_audit":
      return t("sbProfileSecurityAudit");
    case "general_auto":
      return t("sbProfileGeneralAuto");
    default: {
      const zh = getLang() === "zh";
      const base = (zh ? profileObj?.name_zh || profileObj?.name : profileObj?.name || profileObj?.name_zh) || key;
      return includeStar && profileObj && !profileObj.builtin ? `${base} ★` : base;
    }
  }
}

export function profileShortLabel(id: string, profileObj?: DomainProfilePayload | null): string {
  if ((id || "").trim() === "none") return t("sbProfileNoneShort");
  const full = profileDisplayLabel(id, profileObj, false);
  const parenIdx = full.search(/[（(]/);
  return parenIdx > 0 ? full.slice(0, parenIdx).trim() : full;
}

export function intensityDisplayLabel(intensity: CollaborationIntensity): string {
  if (intensity === "light") return t("sbIntensityLight");
  if (intensity === "strict") return t("sbIntensityStrict");
  return t("sbIntensityStandard");
}

export function autonomyDisplayLabel(level: AutonomyLevel): string {
  if (level === "autopilot") return t("sbAutonomyAutopilot");
  if (level === "copilot") return t("sbAutonomyCopilot");
  return t("sbAutonomyCheckpoint");
}

export function exhaustedDisplayLabel(val: string): string {
  if (val === "ask_user") return t("sbExhaustedAskChip");
  if (val === "wait_for_reset") return t("sbExhaustedWaitChip");
  return t("sbExhaustedAutoChip");
}

export const ORCH_UI_CSS = `
.intel-strip {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px 12px;
  padding: 10px 14px; border-radius: var(--fg-radius);
  background: linear-gradient(135deg, color-mix(in srgb, var(--fg-accent) 5%, var(--fg-surface)), var(--fg-surface) 58%, color-mix(in srgb, var(--fg-violet) 4%, var(--fg-surface)));
  border: 1px solid var(--fg-border);
  box-shadow: var(--fg-shadow);
}
.intel-strip.is-off {
  background: var(--fg-glass, var(--fg-surface));
}
.intel-strip-left {
  display: flex; align-items: center; flex-wrap: wrap; gap: 7px; min-width: 0;
}
.intel-strip-title {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text);
  letter-spacing: -0.005em;
}
.intel-strip-title svg { color: var(--fg-accent); }
.intel-strip-right {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-left: auto;
}
.intel-lamp {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 2px 9px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  border: 1px solid var(--fg-border); background: var(--fg-surface);
}
.intel-lamp.is-green {
  color: var(--fg-ok);
  background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 32%, transparent);
}
.intel-lamp.is-amber {
  color: var(--fg-warn);
  background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-warn) 36%, transparent);
}
.intel-lamp.is-red {
  color: var(--fg-err);
  background: color-mix(in srgb, var(--fg-err) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-err) 38%, transparent);
}
.intel-pill-violet {
  color: var(--fg-violet);
  background: color-mix(in srgb, var(--fg-violet) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-violet) 32%, transparent);
}
.intel-pill-accent {
  color: var(--fg-accent);
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 32%, transparent);
}
.intel-instant-note {
  font-size: var(--fg-fs-xs); color: var(--fg-subtle);
  display: inline-flex; align-items: center; gap: 4px;
}

.cockpit-head-strip {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px 12px;
  padding: 9px 11px; border-radius: 11px;
  background: color-mix(in srgb, var(--fg-surface-2) 65%, var(--fg-surface));
  border: 1px solid var(--fg-border);
}
.cockpit-switch-pair {
  display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap;
}
.cockpit-switch-label {
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text);
  display: inline-flex; align-items: center; gap: 5px;
}
.cockpit-view-mini {
  display: inline-flex; align-items: center; gap: 6px;
}
.cockpit-view-k {
  font-size: var(--fg-fs-xs); color: var(--fg-subtle); font-weight: var(--fg-w-medium);
  display: inline-flex; align-items: center; gap: 4px;
}
.cockpit-mini-seg {
  display: inline-flex; align-items: center; gap: 2px; padding: 2px;
  border-radius: 999px; background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.cockpit-mini-btn {
  height: 22px; padding: 0 9px; border: 1px solid transparent; border-radius: 999px;
  background: transparent; color: var(--fg-muted);
  font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1;
  cursor: pointer; white-space: nowrap;
  transition: background 140ms ease, color 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
}
.cockpit-mini-btn:hover:not(.is-active) { color: var(--fg-text); }
.cockpit-mini-btn.is-active {
  background: var(--fg-surface); color: var(--fg-accent); font-weight: var(--fg-w-semibold);
  border-color: color-mix(in srgb, var(--fg-accent) 36%, var(--fg-border));
  box-shadow: 0 1px 2px rgba(31, 41, 51, 0.06);
}

.preset-bar {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
}
.preset-label {
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-subtle);
  margin-right: 2px; flex: none;
}
.preset-pill {
  display: inline-flex; align-items: center; gap: 5px;
  height: 26px; padding: 0 10px; border-radius: 999px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  cursor: pointer; white-space: nowrap;
  transition: border-color 150ms ease, background 150ms ease, color 150ms ease, transform 120ms ease, box-shadow 150ms ease;
}
.preset-pill:hover { color: var(--fg-text); border-color: var(--fg-border-strong); background: var(--fg-surface-2); }
.preset-pill:active { transform: scale(0.97); }
.preset-pill.is-active.is-ok {
  color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-ok) 40%, transparent); font-weight: var(--fg-w-semibold);
}
.preset-pill.is-active.is-info {
  color: var(--fg-info); background: color-mix(in srgb, var(--fg-info) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-info) 40%, transparent); font-weight: var(--fg-w-semibold);
}
.preset-pill.is-active.is-accent {
  color: var(--fg-accent); background: color-mix(in srgb, var(--fg-accent) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 42%, transparent); font-weight: var(--fg-w-semibold);
}
.preset-pill.is-active.is-violet {
  color: var(--fg-violet); background: color-mix(in srgb, var(--fg-violet) 12%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-violet) 42%, transparent); font-weight: var(--fg-w-semibold);
}
.preset-dot { width: 5.5px; height: 5.5px; border-radius: 50%; background: currentColor; opacity: 0.72; flex: none; }

.prof-create-btn {
  display: inline-flex; align-items: center; gap: 4px;
  height: 24px; padding: 0 9px; border-radius: 999px;
  border: 1px dashed color-mix(in srgb, var(--fg-accent) 48%, var(--fg-border-strong));
  background: transparent; color: var(--fg-accent);
  font-family: var(--fg-sans); font-size: 11px; font-weight: var(--fg-w-semibold);
  cursor: pointer; white-space: nowrap;
  transition: background 140ms ease, border-color 140ms ease, color 140ms ease;
}
.prof-create-btn:hover {
  background: color-mix(in srgb, var(--fg-accent) 9%, var(--fg-surface));
  border-style: solid;
}
.prof-create-btn.is-attached {
  border-style: solid;
  border-color: color-mix(in srgb, var(--fg-ok) 55%, var(--fg-border-strong));
  background: color-mix(in srgb, var(--fg-ok) 12%, var(--fg-surface));
  color: var(--fg-ok);
}
.prof-create-btn.is-attached:hover {
  background: color-mix(in srgb, var(--fg-ok) 18%, var(--fg-surface));
}
.prof-creator {
  display: grid; gap: 8px; padding: 11px 12px; border-radius: 11px;
  border: 1px solid color-mix(in srgb, var(--fg-accent) 34%, var(--fg-border));
  background: linear-gradient(155deg, color-mix(in srgb, var(--fg-accent) 5%, var(--fg-surface)), var(--fg-surface-2));
  box-shadow: var(--fg-shadow);
}
.prof-creator-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
}
.prof-creator-title {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.prof-creator-title svg { color: var(--fg-accent); }
.prof-creator-field {
  display: grid; gap: 4px;
}
.prof-creator-field label {
  font-size: 11px; font-weight: var(--fg-w-medium); color: var(--fg-muted);
}
.prof-creator-textarea {
  width: 100%; min-height: 76px; padding: 7px 9px; resize: vertical;
  font-size: var(--fg-fs-xs); line-height: 1.5;
}
.prof-creator-foot {
  display: flex; align-items: center; justify-content: flex-end; gap: 6px; flex-wrap: wrap;
}
.cm-mini-btn {
  height: 22px; padding: 0 8px; font-size: 11px; border-radius: 7px;
}

.ts-wrap {
  display: grid; gap: 10px;
}
.ts-agy-rec {
  display: grid; gap: 4px; padding: 9px 11px; border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--fg-ok) 32%, var(--fg-border));
  background: linear-gradient(135deg,
    color-mix(in srgb, var(--fg-ok) 9%, var(--fg-surface)),
    color-mix(in srgb, var(--fg-accent) 5%, var(--fg-surface)) 65%,
    color-mix(in srgb, var(--fg-violet) 5%, var(--fg-surface)));
  box-shadow: 0 2px 10px color-mix(in srgb, var(--fg-ok) 8%, transparent);
}
.ts-agy-rec-top {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px;
}
.ts-agy-rec-left {
  display: inline-flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0;
}
.ts-agy-rec-kicker {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 11px; font-weight: var(--fg-w-semibold); color: var(--fg-ok);
}
.ts-agy-rec-kicker svg { width: 13px; height: 13px; color: var(--fg-ok); }
.ts-agy-rec-model {
  font-family: var(--fg-mono); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-bold); color: var(--fg-text);
  padding: 1px 7px; border-radius: 6px;
  background: var(--fg-surface);
  border: 1px solid color-mix(in srgb, var(--fg-ok) 26%, var(--fg-border));
}
.ts-agy-rec-effort {
  display: inline-flex; align-items: center;
  padding: 1px 7px; border-radius: 999px;
  font-size: 10.5px; font-weight: var(--fg-w-semibold);
  color: var(--fg-violet);
  background: color-mix(in srgb, var(--fg-violet) 12%, var(--fg-surface));
  border: 1px solid color-mix(in srgb, var(--fg-violet) 34%, transparent);
}
.ts-agy-rec-role {
  font-size: 11px; color: var(--fg-muted); line-height: 1.4;
}
.ts-pipeline {
  position: relative; display: grid; gap: 8px;
}
.ts-pipeline::before {
  content: "";
  position: absolute; left: 19px; top: 20px; bottom: 20px; width: 2px; border-radius: 999px;
  background: linear-gradient(180deg,
    color-mix(in srgb, var(--fg-accent) 45%, transparent),
    color-mix(in srgb, var(--fg-info) 45%, transparent) 50%,
    color-mix(in srgb, var(--fg-violet) 45%, transparent));
  pointer-events: none;
}
.ts-stage-card {
  position: relative;
  display: grid; gap: 7px; padding: 9px 10px; border-radius: 10px;
  border: 1px solid var(--fg-border);
  background: var(--fg-surface);
  transition: border-color 160ms ease, box-shadow 160ms ease, opacity 160ms ease;
}
.ts-stage-card:hover {
  border-color: color-mix(in srgb, var(--fg-accent) 32%, var(--fg-border));
  box-shadow: 0 2px 8px color-mix(in srgb, var(--fg-accent) 7%, transparent);
}
.ts-stage-card.is-dimmed {
  opacity: 0.58;
  background: color-mix(in srgb, var(--fg-surface-2) 68%, var(--fg-surface));
}
.ts-stage-head {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px;
}
.ts-stage-title {
  display: inline-flex; align-items: center; gap: 7px; min-width: 0;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.ts-stage-sub {
  font-size: 11px; font-weight: var(--fg-w-normal); color: var(--fg-subtle);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.ts-stage-agent-tag {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 2px 7px; border-radius: 999px;
  font-size: 10.5px; font-weight: var(--fg-w-medium); line-height: 1.4;
  background: var(--fg-surface); border: 1px solid var(--fg-border); color: var(--fg-text);
  white-space: nowrap;
}
.ts-stage-num {
  position: relative; z-index: 1; flex: none;
  display: inline-flex; align-items: center; justify-content: center;
  width: 20px; height: 20px; border-radius: 50%;
  font-family: var(--fg-mono); font-size: 10px; font-weight: var(--fg-w-bold);
  color: var(--fg-accent);
  background: color-mix(in srgb, var(--fg-accent) 13%, var(--fg-surface));
  border: 1.5px solid color-mix(in srgb, var(--fg-accent) 44%, transparent);
  box-shadow: 0 0 0 3px var(--fg-surface);
}
.ts-stage-num.is-stage2 {
  color: var(--fg-info);
  background: color-mix(in srgb, var(--fg-info) 13%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-info) 44%, transparent);
}
.ts-stage-num.is-stage3 {
  color: var(--fg-violet);
  background: color-mix(in srgb, var(--fg-violet) 13%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-violet) 44%, transparent);
}
.ts-controls-2 {
  display: grid; grid-template-columns: minmax(0, 1.48fr) minmax(0, 0.82fr); gap: 6px;
  padding-left: 27px;
}
.ts-foot {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px 10px;
  padding-top: 2px;
}
.ts-hybrid-note {
  font-size: 11px; color: var(--fg-subtle); line-height: 1.42;
}
.sb-ready-pipeline {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px;
}
.sb-ready-meta {
  display: inline-flex; align-items: center; flex-wrap: wrap; gap: 5px; min-width: 0;
}
.fg-select-styled.is-override {
  border-color: color-mix(in srgb, var(--fg-violet) 48%, var(--fg-border)) !important;
  color: var(--fg-violet);
  font-weight: var(--fg-w-semibold);
}
.fg-acc-head-left { flex: 1; min-width: 0; }
.cm-summary-pill {
  max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

.cockpit-core {
  display: grid; gap: 11px;
  padding: 2px 0;
}
.cockpit-row {
  display: grid; gap: 6px; min-width: 0;
}
.cockpit-row-head {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 5px 8px;
}
.cockpit-row-title {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.cockpit-row-meta {
  display: inline-flex; align-items: center; gap: 6px;
}
.ui-seg {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 3px;
  padding: 3px; border-radius: 10px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.ui-seg.is-3col { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.ui-seg.is-disabled { opacity: 0.48; pointer-events: none; }
.ui-seg-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 4px;
  min-width: 0; padding: 6px 8px; border-radius: 7.5px;
  border: 1px solid transparent; background: transparent;
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  line-height: 1.3; cursor: pointer; text-align: center;
  transition: background 150ms ease, color 150ms ease, border-color 150ms ease, box-shadow 150ms ease;
}
.ui-seg-btn:hover:not(.is-active) {
  color: var(--fg-text);
  background: color-mix(in srgb, var(--fg-surface) 60%, transparent);
}
.ui-seg-btn.is-active {
  background: var(--fg-surface);
  border-color: color-mix(in srgb, var(--fg-accent) 42%, var(--fg-border));
  color: var(--fg-accent);
  font-weight: var(--fg-w-semibold);
  box-shadow: 0 1px 3px rgba(31, 41, 51, 0.08);
}
.ui-seg-btn.is-active.is-ok-tone {
  border-color: color-mix(in srgb, var(--fg-ok) 44%, var(--fg-border));
  color: var(--fg-ok);
}
.ui-seg-btn.is-active.is-info-tone {
  border-color: color-mix(in srgb, var(--fg-info) 44%, var(--fg-border));
  color: var(--fg-info);
}
.ui-seg-btn.is-active.is-warn-tone {
  border-color: color-mix(in srgb, var(--fg-warn) 46%, var(--fg-border));
  color: var(--fg-warn);
}
.ui-seg-btn.is-active.is-violet-tone {
  border-color: color-mix(in srgb, var(--fg-violet) 44%, var(--fg-border));
  color: var(--fg-violet);
}

.cockpit-accordions {
  display: grid; gap: 8px;
}
.gr-quick-btn {
  padding: 2px 9px !important; font-size: 11px !important; line-height: 1.4;
  min-height: 22px; white-space: nowrap;
}
.gr-list { display: grid; gap: 5px; }
.gr-target {
  display: grid; gap: 4px; padding: 7px 9px; border-radius: 8px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
}
.gr-target-top {
  display: flex; align-items: center; justify-content: space-between; gap: 6px; min-width: 0;
}
.gr-target-path {
  font-size: 11px; color: var(--fg-text); min-width: 0;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.gr-target-meta {
  display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px;
  font-size: 10.5px; color: var(--fg-subtle);
}
.gr-warn {
  font-size: 10.5px; line-height: 1.4; padding: 4px 7px; border-radius: 6px;
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
  border: 1px solid color-mix(in srgb, var(--fg-warn) 28%, var(--fg-border));
  color: var(--fg-warn);
}
.gr-info-note {
  font-size: 10.5px; line-height: 1.45; padding: 5px 8px; border-radius: 6px;
  background: color-mix(in srgb, var(--fg-accent) 7%, var(--fg-surface));
  border: 1px solid color-mix(in srgb, var(--fg-accent) 22%, var(--fg-border));
  color: var(--fg-muted);
}
.gr-err {
  font-size: 10.5px; line-height: 1.4; padding: 4px 7px; border-radius: 6px;
  background: color-mix(in srgb, var(--fg-err) 10%, var(--fg-surface));
  border: 1px solid color-mix(in srgb, var(--fg-err) 28%, var(--fg-border));
  color: var(--fg-err);
}
.gr-points {
  margin: 0; padding-left: 16px; display: grid; gap: 4px;
  font-size: 11px; line-height: 1.48; color: var(--fg-muted);
}
.gr-points li { padding-left: 2px; }
.gr-section-label {
  font-size: 10.5px; font-weight: var(--fg-w-semibold); color: var(--fg-subtle);
  letter-spacing: 0.02em;
}
.gr-actions {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  padding-top: 2px;
}
.pi-panel {
  display: grid; gap: 8px; padding: 9px 10px; border-radius: 9px;
  border: 1px solid color-mix(in srgb, var(--fg-violet) 26%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-violet) 4%, var(--fg-surface-2));
}
.codex-rt-panel {
  display: grid; gap: 8px; padding: 9px 10px; border-radius: 9px;
  border: 1px solid color-mix(in srgb, var(--fg-accent) 26%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 4%, var(--fg-surface-2));
}
.pi-kv-grid {
  display: grid; gap: 4px;
}
.pi-kv {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  font-size: 11px; color: var(--fg-muted);
}
.pi-kv-k { color: var(--fg-subtle); flex: none; }
.pi-kv-v {
  color: var(--fg-text); text-align: right; min-width: 0;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.codex-rt-rules-ctrl {
  display: inline-flex; align-items: center; gap: 7px; flex: none;
}
.pi-engine-head-right {
  display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap;
  margin-left: auto; max-width: 100%;
}
.cockpit-micro-desc {
  font-size: var(--fg-fs-xs); color: var(--fg-subtle); line-height: 1.48; margin: 0;
}
.cockpit-inline-num {
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
}
.cockpit-inline-num label {
  font-size: var(--fg-fs-xs); color: var(--fg-muted); font-weight: var(--fg-w-medium);
}
.cockpit-inline-num input {
  width: 78px; height: 28px; text-align: center;
}

.routing-rule-box {
  display: grid; gap: 4px; padding: 8px 10px; border-radius: 9px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  font-size: var(--fg-fs-xs); color: var(--fg-muted); line-height: 1.5;
}
.routing-rule-head {
  display: flex; align-items: center; gap: 6px;
  font-weight: var(--fg-w-semibold); color: var(--fg-text);
}

.profile-list {
  display: grid; gap: 5px;
}
.profile-row {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 6px 8px; border-radius: 8px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  font-size: var(--fg-fs-xs);
}
.profile-row-main {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0;
}
.profile-row-id { font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.profile-row-meta { color: var(--fg-subtle); }
.profile-del-btn { height: 22px; padding: 0 8px; font-size: 11px; }
.profile-editor-foot {
  display: flex; justify-content: flex-end; gap: 6px;
}

.quality-metrics-row {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px;
}
.quality-metric-tile {
  display: grid; gap: 2px; padding: 8px 10px; border-radius: 9px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
}
.quality-metric-k { font-size: 11px; color: var(--fg-subtle); }
.quality-metric-v { font-family: var(--fg-mono); font-size: var(--fg-fs-md); font-weight: var(--fg-w-bold); color: var(--fg-text); }
.quality-metric-v.is-ok { color: var(--fg-ok); }
.quality-metric-v.is-warn { color: var(--fg-warn); }
.quality-blockers-row {
  display: flex; align-items: center; flex-wrap: wrap; gap: 5px;
  font-size: var(--fg-fs-xs); color: var(--fg-muted);
}

.wave-mini-card {
  display: grid; gap: 5px; padding: 8px 10px; border-radius: 9px;
  border: 1px solid color-mix(in srgb, var(--fg-accent) 34%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 6%, var(--fg-surface));
}
.wave-mini-head {
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.wave-mini-track {
  height: 5px; border-radius: 999px; overflow: hidden;
  background: color-mix(in srgb, var(--fg-accent) 16%, var(--fg-surface-2));
}
.wave-mini-fill {
  height: 100%; border-radius: inherit; background: var(--fg-accent);
  transition: width 260ms cubic-bezier(.22,1,.36,1);
}

.profile-dist-list { display: grid; gap: 7px; }
.profile-dist-row { display: grid; gap: 4px; }
.profile-dist-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  font-size: var(--fg-fs-xs);
}
.profile-dist-name { font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.profile-dist-val { color: var(--fg-subtle); }

.sb-ready-card {
  display: grid; gap: 8px; padding: 9px 10px; border-radius: 10px;
  border: 1px solid var(--fg-border);
  background: linear-gradient(145deg, color-mix(in srgb, var(--fg-accent) 4%, var(--fg-surface-2)), var(--fg-surface));
}
.sb-ready-card.is-off {
  border-color: color-mix(in srgb, var(--fg-warn) 28%, var(--fg-border));
  background: linear-gradient(145deg, color-mix(in srgb, var(--fg-warn) 5%, var(--fg-surface)), var(--fg-surface-2));
}
.sb-ready-desc {
  font-size: var(--fg-fs-xs); color: var(--fg-muted); line-height: 1.5; margin: 0;
}
.sb-ready-actions {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
}
.sb-ready-enable-btn {
  height: 28px; padding: 0 12px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold);
  box-shadow: 0 2px 8px color-mix(in srgb, var(--fg-accent) 24%, transparent);
}
.ts-controls-3 {
  display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1.35fr) minmax(84px, 0.72fr); gap: 6px;
}
.ts-ctrl-field {
  display: grid; gap: 3px; min-width: 0;
}
.ts-ctrl-label {
  font-size: 10px; color: var(--fg-subtle); font-weight: var(--fg-w-medium);
}
.ts-ctrl-field select {
  width: 100%; min-width: 0;
}
@media (max-width: 520px) {
  .ts-controls-3 {
    grid-template-columns: minmax(0, 1fr);
  }
}
${ENGINE_UI_STYLES}
${AGENTS_HUB_STYLES}
`;

export interface LiveIntelStripOpts {
  prefs: UserPrefsPayload;
  quota: QuotaPayload | null;
  snapshot: TelemetrySnapshot | null;
  domainProfiles: DomainProfilePayload[];
}

export function renderLiveIntelStrip(opts: LiveIntelStripOpts): string {
  const { prefs, quota, snapshot, domainProfiles } = opts;
  const enabled = prefs.codex_enabled !== false;
  const prof = normalizeDefaultProfile(prefs.default_profile);
  const intensity = normalizeCollaborationIntensity(prefs.collaboration_intensity);
  const autonomy = normalizeAutonomyLevel(prefs.default_autonomy);
  const elastic = normalizeQuotaElasticity(prefs.quota_elasticity);
  const guardPct = Math.max(0, Math.min(50, Number(prefs.quota_guard_5h_min_remaining_percent ?? 5)));
  const wm = computeQuotaWatermark(quota, guardPct);
  const qs = snapshot?.stats?.quality_summary;
  const activeWaves = snapshot?.active_waves || [];
  const profLabel =
    prof === "auto"
      ? t("intelAutoMatch")
      : profileShortLabel(prof, domainProfiles.find((p) => p.id === prof));
  const intensityPillCls = intensity === "strict" ? "intel-pill-violet" : intensity === "light" ? "pill-ok" : "intel-pill-accent";
  const firstPassHtml =
    qs && qs.total_reviews > 0 && qs.first_pass_rate !== null
      ? `<span class="pill ${qs.first_pass_rate >= 70 ? "pill-ok" : "pill-run"} mono tabular">${escapeHtml(t("intelFirstPassShort", { rate: `${qs.first_pass_rate}%` }))}</span>`
      : "";
  const waveHtml = activeWaves.length
    ? `<span class="pill intel-pill-accent mono tabular"><span class="dot dot-pulse"></span>${escapeHtml(
        t("intelWaveActive", {
          done: activeWaves[0].aggregated.completed_count,
          total: activeWaves[0].aggregated.total_count,
        }),
      )}</span>`
    : "";

  return `<section class="intel-strip ${enabled ? "" : "is-off"}" aria-label="${escapeHtml(t("intelEngineLabel"))}">
    <div class="intel-strip-left">
      <span class="intel-strip-title">${ICONS.spark}<span>${escapeHtml(t("intelEngineLabel"))}</span></span>
      ${
        enabled
          ? `<span class="intel-lamp is-${wm.zone}"><span class="dot ${wm.zone === "green" ? "" : "dot-pulse"}"></span>${escapeHtml(wm.label)}</span>
             <span class="pill intel-pill-violet">${escapeHtml(profLabel)}</span>
             <span class="pill ${intensityPillCls}">${escapeHtml(intensityDisplayLabel(intensity))}</span>
             <span class="pill ${autonomy === "autopilot" ? "intel-pill-violet" : autonomy === "copilot" ? "pill-info" : "intel-pill-accent"}">${escapeHtml(autonomyDisplayLabel(autonomy))}</span>
             ${
               elastic.enabled
                 ? `<span class="pill ${elastic.mode === "conservative" ? "pill-ok" : elastic.mode === "aggressive" ? "intel-pill-violet" : "pill-info"}">${escapeHtml(elastic.mode === "conservative" ? t("sbElasticityConservative") : elastic.mode === "aggressive" ? t("sbElasticityAggressive") : t("sbElasticityBalanced"))}</span>`
                 : ""
             }
             ${waveHtml}
             ${firstPassHtml}`
          : `<span class="pill pill-run"><span class="dot"></span>${escapeHtml(t("intelEngineOff"))}</span>`
      }
    </div>
    <div class="intel-strip-right">
      <span class="intel-instant-note">${ICONS.check}<span>${escapeHtml(t("intelInstantHint"))}</span></span>
    </div>
  </section>`;
}

const EFFORT_LADDER = ["low", "medium", "high", "xhigh", "max", "ultra"] as const;

function stepEffortUi(effort: string, delta: number): string {
  if (effort === "persistent") {
    return delta >= 0 ? "persistent" : "xhigh";
  }
  const idx = EFFORT_LADDER.indexOf(effort as (typeof EFFORT_LADDER)[number]);
  if (idx < 0) return effort;
  const clamped = Math.max(0, Math.min(EFFORT_LADDER.length - 1, idx + delta));
  return EFFORT_LADDER[clamped];
}

function classifyQuotaZoneUi(quota?: QuotaPayload | null): "green" | "amber" | "red" {
  const c5 = typeof quota?.primary?.remaining_percent === "number" ? quota.primary.remaining_percent : 100;
  const c7 = typeof quota?.secondary?.remaining_percent === "number" ? quota.secondary.remaining_percent : 100;
  if (c5 <= 20 || c7 <= 10) return "red";
  if (c5 <= 50 || c7 <= 25) return "amber";
  return "green";
}

export function resolveEffectiveStageSummary(
  prefs: UserPrefsPayload,
  wf: TwoStageWorkflowPayload,
  quota?: QuotaPayload | null,
): {
  model: string;
  design: string;
  develop: string;
  verify: string;
  isManual: boolean;
  isElasticTrimmed: boolean;
} {
  if (prefs.mode === "manual") {
    const fixed = prefs.manual_reasoning_effort || "medium";
    const manualModel = prefs.manual_model || wf.delivery.codex_model;
    return {
      model: manualModel,
      design: fixed,
      develop: fixed,
      verify: fixed,
      isManual: true,
      isElasticTrimmed: false,
    };
  }
  let design = wf.design.codex_effort;
  let develop = wf.delivery.codex_effort;
  let verify = wf.delivery.review_codex_effort;
  const elastic = normalizeQuotaElasticity(prefs.quota_elasticity);
  let isElasticTrimmed = false;
  if (elastic.enabled && quota?.available) {
    const zone = classifyQuotaZoneUi(quota);
    if (zone === "amber") {
      if (elastic.mode === "conservative") {
        design = stepEffortUi(design, -1);
        develop = stepEffortUi(develop, -1);
        verify = stepEffortUi(verify, -1);
        isElasticTrimmed = true;
      } else if (elastic.mode === "balanced") {
        design = stepEffortUi(design, -1);
        verify = stepEffortUi(verify, -1);
        isElasticTrimmed = true;
      }
    } else if (zone === "red") {
      const step = elastic.mode === "conservative" ? -2 : -1;
      design = stepEffortUi(design, step);
      develop = stepEffortUi(develop, step);
      verify = stepEffortUi(verify, step);
      isElasticTrimmed = true;
    }
  }
  return {
    model: wf.delivery.codex_model,
    design,
    develop,
    verify,
    isManual: false,
    isElasticTrimmed,
  };
}

export interface OrchestrationCockpitOpts {
  scope: "dashboard" | "sidebar";
  prefs: UserPrefsPayload;
  savedPrefs: UserPrefsPayload;
  quota?: QuotaPayload | null;
  modelOptions: { id: string; label: string }[];
  getSupportedEfforts: (modelId?: string | null) => string[];
  domainProfiles: DomainProfilePayload[];
  inspectedProfileId?: string;
  profileCreatorOpen?: boolean;
  profileCreatorAttached?: boolean;
  agentCreatorAttached?: boolean;
  profileCreatorTemplate?: ProfileCreatorTemplateStyle;
  profileCreatorBaseId?: string;
  profileCreatorNameDraft?: string;
  profileCreatorSourceDraft?: string;
  profileCreatorLaunching?: boolean;
  snapshot: TelemetrySnapshot | null;
  accordions: { model: boolean; exhausted: boolean; profiles: boolean; rules?: boolean; pi?: boolean };
  includeQuotaPolicies?: boolean;
  globalRules?: GlobalRulesPayload | null;
  globalRulesLoading?: boolean;
  globalRulesBusy?: boolean;
  globalRulesError?: string | null;
  piAgent?: PiAgentStatusPayload | null;
  piAgentLoading?: boolean;
  piAgentBusy?: boolean;
  piAgentError?: string | null;
  codexInstallBusy?: boolean;
  codexInstallError?: string | null;
  engines?: EngineSummaryPayload[] | null;
  engineTesting?: boolean;
  engineTestResult?: EngineTestResultPayload | null;
  customEngineDraft?: CustomEngineDraftState | null;
}

export function renderCodexRuntimeDetailsPanel(opts: {
  data: PiAgentStatusPayload["codex_runtime"] | null | undefined;
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  globalRules?: GlobalRulesPayload | null;
  globalRulesLoading?: boolean;
  globalRulesBusy?: boolean;
  globalRulesError?: string | null;
}): string {
  const {
    data,
    loading = false,
    busy = false,
    error = null,
    globalRules = null,
    globalRulesLoading = false,
    globalRulesBusy = false,
    globalRulesError = null,
  } = opts;
  const sourceSuffix =
    data?.source === "managed" ? ` · ${t("codexRtSourceManaged")}` : "";
  const runtimeText = !data
    ? "—"
    : data.installed
      ? data.version
        ? `v${data.version} · ${data.source === "managed" ? t("codexRtSourceManaged") : t("codexRtDetected")}`
        : `${t("codexRtDetected")}${sourceSuffix}`
      : t("codexRtMissing");
  const pathText = data?.codex_exe ? shortenRulePath(data.codex_exe) : "—";
  const emailLabel = data?.email
    ? data.plan_type
      ? `${data.email} · ${data.plan_type.toUpperCase()}`
      : data.email
    : "ChatGPT";
  const authText = !data
    ? "—"
    : data.auth_ready
      ? data.auth_mode === "api_key"
        ? t("codexRtAuthApiKey")
        : t("codexRtAuthOk", { email: emailLabel })
      : data.auth_mode === "api_key"
        ? t("codexRtAuthApiKey")
        : t("codexRtAuthMissing");
  const hintText = !data
    ? t("codexRtHintReady")
    : !data.installed
      ? t("codexRtHintNotInstalled")
      : !data.auth_ready
        ? data.auth_mode === "api_key"
          ? t("codexRtHintApiKeyDisabled")
          : t("codexRtHintNoAuth")
        : t("codexRtHintReady");

  let rulesPill = `<span class="pill">${escapeHtml(t("antiDefStatusLoading"))}</span>`;
  let rulesSwitchOn = false;
  let rulesSwitchAction: "apply" | "adopt_manual" | "remove" | "" = "";
  let rulesSwitchTip = t("accAntiDefTip");
  if (globalRulesError && !globalRules) {
    rulesPill = `<span class="pill pill-err">${escapeHtml(t("antiDefStatusError"))}</span>`;
  } else if (globalRules) {
    const c = globalRules.counts;
    const readyCount = c.managed_current + c.manual_present;
    const actionableTotal = Math.max(1, c.total - c.skipped);
    switch (globalRules.summary_status) {
      case "applied":
        rulesPill = `<span class="pill pill-ok">${escapeHtml(t("antiDefStatusApplied"))}</span>`;
        rulesSwitchOn = true;
        if (globalRules.can_remove) rulesSwitchAction = "remove";
        break;
      case "manual":
        rulesPill = `<span class="pill pill-info">${escapeHtml(t("antiDefStatusManual"))}</span>`;
        rulesSwitchOn = false;
        if (globalRules.can_adopt_manual) {
          rulesSwitchAction = "adopt_manual";
          rulesSwitchTip = t("antiDefAdoptTip");
        }
        break;
      case "outdated":
        rulesPill = `<span class="pill intel-pill-accent">${escapeHtml(t("antiDefStatusOutdated"))}</span>`;
        rulesSwitchOn = false;
        if (globalRules.can_apply) rulesSwitchAction = "apply";
        break;
      case "partial":
        rulesPill = `<span class="pill pill-run mono tabular">${escapeHtml(t("antiDefStatusPartial", { done: readyCount, total: actionableTotal }))}</span>`;
        rulesSwitchOn = false;
        if (globalRules.can_apply) rulesSwitchAction = "apply";
        break;
      case "conflict":
        rulesPill = `<span class="pill pill-err">${escapeHtml(t("antiDefStatusConflict"))}</span>`;
        rulesSwitchOn = false;
        if (globalRules.can_apply) rulesSwitchAction = "apply";
        break;
      case "error":
        rulesPill = `<span class="pill pill-err">${escapeHtml(t("antiDefStatusError"))}</span>`;
        rulesSwitchOn = false;
        if (globalRules.can_apply) rulesSwitchAction = "apply";
        break;
      default:
        rulesPill = `<span class="pill pill-run">${escapeHtml(t("antiDefStatusMissing"))}</span>`;
        rulesSwitchOn = false;
        if (globalRules.can_apply) rulesSwitchAction = "apply";
        break;
    }
  }
  const rulesDisabled = globalRulesBusy || globalRulesLoading || !rulesSwitchAction;

  const canSetupCodex = data ? data.can_setup !== false : true;
  const npmMissingTip = data && data.can_setup === false ? t("codexRtNpmMissingHint") : "";

  return `<div class="codex-rt-panel">
    ${busy ? `<div class="gr-info-note">${escapeHtml(t("codexRtInstallingHint"))}</div>` : ""}
    ${error ? `<div class="gr-err">${escapeHtml(error)}</div>` : ""}
    ${globalRulesError ? `<div class="gr-err">${escapeHtml(globalRulesError)}</div>` : ""}
    <div class="pi-kv-grid">
      <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("codexRtRuntimeLabel"))}</span><span class="pi-kv-v mono">${escapeHtml(runtimeText)}</span></div>
      <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("codexRtPathLabel"))}</span><span class="pi-kv-v mono" title="${escapeHtml(data?.codex_exe || "")}">${escapeHtml(pathText)}</span></div>
      <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("codexRtAuthLabel"))}</span><span class="pi-kv-v">${escapeHtml(authText)}</span></div>
      <div class="pi-kv">
        <span class="pi-kv-k" style="display:inline-flex;align-items:center;gap:4px;">${escapeHtml(t("accAntiDefTitle"))}${helpTip(t("accAntiDefTip"))}</span>
        <span class="codex-rt-rules-ctrl">
          ${rulesPill}
          <button type="button" class="agy-switch" role="switch" aria-checked="${rulesSwitchOn}" aria-label="${escapeHtml(t("accAntiDefTitle"))}" title="${escapeHtml(rulesSwitchTip)}" ${rulesSwitchAction ? `data-global-rules-action="${rulesSwitchAction}"` : ""} ${rulesDisabled ? "disabled" : ""}>
            <span class="agy-switch-thumb"></span>
          </button>
        </span>
      </div>
    </div>
    <p class="cockpit-micro-desc">${escapeHtml(hintText)}</p>
    ${data && !data.installed && data.can_setup === false ? `<p class="cockpit-micro-desc">${escapeHtml(t("codexRtNpmMissingHint"))}</p>` : ""}
    <div class="gr-actions">
      ${
        data && !data.installed
          ? `<button type="button" class="btn btn-primary" data-codex-runtime-action="install" ${npmMissingTip ? `data-opt-tip="${escapeHtml(npmMissingTip)}"` : ""} ${busy || loading || !canSetupCodex ? "disabled" : ""}>${ICONS.bolt}<span>${escapeHtml(busy ? t("codexRtBtnInstalling") : t("codexRtBtnInstall"))}</span></button>
             <button type="button" class="btn btn-subtle" data-codex-runtime-action="copy_install" ${busy ? "disabled" : ""}>${ICONS.copy}<span>${escapeHtml(t("codexRtBtnCopyInstall"))}</span></button>`
          : ""
      }
      <button type="button" class="btn ${data && data.installed && !data.auth_ready ? "btn-primary" : "btn-subtle"}" data-codex-runtime-action="open_accounts"><span>${escapeHtml(t("codexRtBtnManageCreds"))}</span></button>
      ${
        data?.can_remove_managed
          ? `<button type="button" class="btn btn-danger" data-codex-runtime-action="remove_managed" ${busy || loading ? "disabled" : ""}><span>${escapeHtml(t("codexRtBtnRemoveManaged"))}</span></button>`
          : ""
      }
      <button type="button" class="btn btn-subtle" data-pi-action="refresh" ${busy || loading || globalRulesLoading ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("antiDefBtnRefresh"))}</span></button>
    </div>
  </div>`;
}

export function renderPiAgentDetailsPanel(opts: {
  data: PiAgentStatusPayload | null | undefined;
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
}): string {
  const { data, loading = false, busy = false, error = null } = opts;
  const sourceLabel =
    data?.source === "managed"
      ? t("piSourceManaged")
      : data?.source === "global"
        ? t("piSourceGlobal")
        : data?.source === "env"
          ? t("piSourceEnv")
          : t("piSourceNone");
  const runtimeText = data?.installed
    ? `v${data.version || data.pinned_version} · ${sourceLabel}`
    : t("piSourceNone");
  const emailText = data?.auth?.email || data?.auth?.provider || "openai-codex";
  const authText = data?.auth?.pi_auth_synced
    ? t("piAuthSynced", { email: emailText })
    : data?.auth?.codex_auth_available
      ? t("piAuthAvailable", { email: emailText })
      : t("piAuthMissing");
  const shellText = data
    ? data.git_bash_ok
      ? data.git_bash
        ? `${t("piShellReady")} (${shortenRulePath(data.git_bash)})`
        : t("piShellReady")
      : t("piShellFallback")
    : "—";
  const nodeText = data?.node_version
    ? `${data.node_version}${data.node_ok ? "" : ` (${t("piStatusNodeMissing")})`}`
    : data
      ? t("piStatusNodeMissing")
      : "—";

  return `<div class="pi-panel">
    ${busy ? `<div class="gr-info-note">${escapeHtml(t("piInstallingHint"))}</div>` : ""}
    ${error ? `<div class="gr-err">${escapeHtml(error)}</div>` : ""}
    <div class="pi-kv-grid">
      <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("piRuntimeLabel"))}</span><span class="pi-kv-v mono">${escapeHtml(runtimeText)}</span></div>
      <div class="pi-kv"><span class="pi-kv-k">Node.js</span><span class="pi-kv-v mono">${escapeHtml(nodeText)}</span></div>
      <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("piAuthLabel"))}</span><span class="pi-kv-v">${escapeHtml(authText)}</span></div>
      <div class="pi-kv"><span class="pi-kv-k">${escapeHtml(t("piShellLabel"))}</span><span class="pi-kv-v mono" title="${escapeHtml(data?.git_bash || "")}">${escapeHtml(shellText)}</span></div>
    </div>
    <p class="cockpit-micro-desc">${escapeHtml(t("piSandboxNotice"))}</p>
    <div class="gr-actions">
      ${
        !data?.ready
          ? `<button type="button" class="btn btn-primary" data-pi-action="setup_and_use" ${busy || loading || (data && !data.can_setup && !data.installed) ? "disabled" : ""}>${ICONS.bolt}<span>${escapeHtml(busy ? t("piBtnBusy") : t("piBtnSetupAndUse"))}</span></button>`
          : `<button type="button" class="btn btn-subtle" data-pi-action="sync_auth" ${busy || loading ? "disabled" : ""}><span>${escapeHtml(busy ? t("piBtnBusy") : t("piBtnSyncAuth"))}</span></button>`
      }
      <button type="button" class="btn btn-subtle" data-codex-runtime-action="open_accounts"><span>${escapeHtml(t("codexRtBtnManageCreds"))}</span></button>
      ${
        data?.installed
          ? `<button type="button" class="btn btn-subtle" data-pi-action="reinstall" ${busy || loading ? "disabled" : ""}><span>${escapeHtml(t("piBtnReinstall"))}</span></button>`
          : ""
      }
      ${
        data?.can_remove_managed
          ? `<button type="button" class="btn btn-danger" data-pi-action="remove_managed" ${busy || loading ? "disabled" : ""}><span>${escapeHtml(t("piBtnRemoveManaged"))}</span></button>`
          : ""
      }
      <button type="button" class="btn btn-subtle" data-pi-action="refresh" ${busy || loading ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("antiDefBtnRefresh"))}</span></button>
    </div>
  </div>`;
}

export function renderElasticityControl(scope: "dashboard" | "sidebar", prefs: UserPrefsPayload): string {
  const dataPrefix = scope === "dashboard" ? "orch" : "set";
  const elasticVal = normalizeQuotaElasticity(prefs.quota_elasticity);
  const effectiveActive = elasticVal.enabled;
  return `<div class="cockpit-row">
    <div class="cockpit-row-head">
      <span class="cockpit-row-title">${escapeHtml(t("sbElasticityTitle"))}${helpTip(t("sbElasticityDesc"))}</span>
      <div class="cockpit-row-meta">
        <button type="button" class="agy-switch" role="switch" aria-checked="${effectiveActive}" aria-label="${escapeHtml(t("sbElasticityEnable"))}" data-${dataPrefix}-elastic-toggle>
          <span class="agy-switch-thumb"></span>
        </button>
      </div>
    </div>
    ${
      effectiveActive
        ? `<div class="ui-seg is-3col">
            <button type="button" class="ui-seg-btn ${elasticVal.mode === "balanced" ? "is-active" : ""}" data-${dataPrefix}-elastic="balanced" data-opt-tip="${escapeHtml(t("sbElasticityBalancedTip"))}">${escapeHtml(t("sbElasticityBalanced"))}</button>
            <button type="button" class="ui-seg-btn ${elasticVal.mode === "conservative" ? "is-active is-ok-tone" : ""}" data-${dataPrefix}-elastic="conservative" data-opt-tip="${escapeHtml(t("sbElasticityConservativeTip"))}">${escapeHtml(t("sbElasticityConservative"))}</button>
            <button type="button" class="ui-seg-btn ${elasticVal.mode === "aggressive" ? "is-active is-violet-tone" : ""}" data-${dataPrefix}-elastic="aggressive" data-opt-tip="${escapeHtml(t("sbElasticityAggressiveTip"))}">${escapeHtml(t("sbElasticityAggressive"))}</button>
          </div>`
        : ""
    }
  </div>`;
}

export function renderExhaustedControl(scope: "dashboard" | "sidebar", prefs: UserPrefsPayload): string {
  const dataPrefix = scope === "dashboard" ? "orch" : "set";
  const exhaustedVal = normalizeExhaustedBehavior(prefs.quota_exhausted_behavior);
  return `<div class="cockpit-row">
    <div class="cockpit-row-head">
      <span class="cockpit-row-title">${escapeHtml(t("accExhaustedTitle"))}${helpTip(t("sbExhaustedOverviewTip"))}</span>
    </div>
    <div class="ui-seg is-3col" role="group" aria-label="${escapeHtml(t("sbExhaustedBehaviorTitle"))}">
      <button type="button" class="ui-seg-btn ${exhaustedVal === "auto_handback" ? "is-active is-ok-tone" : ""}" data-${dataPrefix}-exhausted="auto_handback" data-opt-tip="${escapeHtml(t("sbExhaustedAutoHandbackDesc"))}">${escapeHtml(t("sbExhaustedAutoHandback"))}</button>
      <button type="button" class="ui-seg-btn ${exhaustedVal === "wait_for_reset" ? "is-active is-info-tone" : ""}" data-${dataPrefix}-exhausted="wait_for_reset" data-opt-tip="${escapeHtml(t("sbExhaustedWaitResetDesc"))}">${escapeHtml(t("sbExhaustedWaitReset"))}</button>
      <button type="button" class="ui-seg-btn ${exhaustedVal === "ask_user" ? "is-active is-warn-tone" : ""}" data-${dataPrefix}-exhausted="ask_user" data-opt-tip="${escapeHtml(t("sbExhaustedAskUserDesc"))}">${escapeHtml(t("sbExhaustedAskUser"))}</button>
    </div>
  </div>`;
}

function formatRuleFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function shortenRulePath(fullPath: string): string {
  const norm = (fullPath || "").replace(/\\/g, "/");
  const parts = norm.split("/").filter(Boolean);
  if (parts.length <= 3) return norm;
  return `…/${parts.slice(-3).join("/")}`;
}

function renderRuleTargetStatusBadge(status: GlobalRuleTargetPayload["status"]): string {
  switch (status) {
    case "managed_current":
      return `<span class="pill pill-ok">${escapeHtml(t("antiDefTargetApplied"))}</span>`;
    case "managed_outdated":
      return `<span class="pill intel-pill-accent">${escapeHtml(t("antiDefTargetOutdated"))}</span>`;
    case "manual_present":
      return `<span class="pill pill-info">${escapeHtml(t("antiDefTargetManual"))}</span>`;
    case "missing":
      return `<span class="pill pill-run">${escapeHtml(t("antiDefTargetMissing"))}</span>`;
    case "conflict":
      return `<span class="pill pill-err">${escapeHtml(t("antiDefTargetConflict"))}</span>`;
    case "skipped":
      return `<span class="pill">${escapeHtml(t("antiDefTargetSkipped"))}</span>`;
    default:
      return `<span class="pill pill-err">${escapeHtml(t("antiDefTargetError"))}</span>`;
  }
}

export function formatGlobalRulesActionToast(
  action: "apply" | "adopt_manual" | "remove",
  data: GlobalRulesPayload,
): { text: string; isError: boolean } {
  const changed = data.counts?.changed ?? 0;
  const issues = (data.counts?.conflict ?? 0) + (data.counts?.error ?? 0) + (data.counts?.skipped ?? 0);
  if (data.outcome === "failed" || !data.ok) {
    return { text: t("antiDefToastFailed", { msg: data.message || "error" }), isError: true };
  }
  if (data.outcome === "partial") {
    return { text: t("antiDefToastPartial", { changed, issues }), isError: false };
  }
  if (data.outcome === "unchanged" || changed === 0) {
    return { text: t("antiDefToastUnchanged"), isError: false };
  }
  if (action === "adopt_manual") {
    return { text: t("antiDefToastAdopted", { n: changed }), isError: false };
  }
  if (action === "remove") {
    return { text: t("antiDefToastRemoved", { n: changed }), isError: false };
  }
  return { text: t("antiDefToastApplied", { n: changed }), isError: false };
}

export function renderAntiDefensiveRulesAccordion(opts: {
  data: GlobalRulesPayload | null | undefined;
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  open: boolean;
}): string {
  const { data, loading = false, busy = false, error = null, open } = opts;
  const isZh = getLang() === "zh";

  let statusPill = `<span class="pill">${escapeHtml(t("antiDefStatusLoading"))}</span>`;
  if (error && !data) {
    statusPill = `<span class="pill pill-err">${escapeHtml(t("antiDefStatusError"))}</span>`;
  } else if (data) {
    const c = data.counts;
    const readyCount = c.managed_current + c.manual_present;
    const actionableTotal = Math.max(1, c.total - c.skipped);
    switch (data.summary_status) {
      case "applied":
        statusPill = `<span class="pill pill-ok">${escapeHtml(t("antiDefStatusApplied"))}</span>`;
        break;
      case "manual":
        statusPill = `<span class="pill pill-info">${escapeHtml(t("antiDefStatusManual"))}</span>`;
        break;
      case "outdated":
        statusPill = `<span class="pill intel-pill-accent">${escapeHtml(t("antiDefStatusOutdated"))}</span>`;
        break;
      case "partial":
        statusPill = `<span class="pill pill-run mono tabular">${escapeHtml(t("antiDefStatusPartial", { done: readyCount, total: actionableTotal }))}</span>`;
        break;
      case "conflict":
        statusPill = `<span class="pill pill-err">${escapeHtml(t("antiDefStatusConflict"))}</span>`;
        break;
      case "error":
        statusPill = `<span class="pill pill-err">${escapeHtml(t("antiDefStatusError"))}</span>`;
        break;
      default:
        statusPill = `<span class="pill pill-run">${escapeHtml(t("antiDefStatusMissing"))}</span>`;
        break;
    }
  }

  const hasCustomManual = Boolean(data?.targets.some((x) => x.status === "manual_present" && !x.manual_equivalent));
  const managedCount = (data?.counts.managed_current || 0) + (data?.counts.managed_outdated || 0);
  const canApply = Boolean(data?.can_apply);
  const canAdopt = Boolean(data?.can_adopt_manual);
  const canRemove = Boolean(data?.can_remove && managedCount > 0);
  const hasConflict = Boolean(data && data.counts.conflict > 0);

  let headerActionHtml = "";
  if (data && canApply) {
    const label =
      data.counts.missing > 0 && (data.counts.managed_current > 0 || data.counts.manual_present > 0)
        ? t("antiDefBtnFill")
        : data.counts.managed_outdated > 0 && data.counts.missing === 0
          ? t("antiDefBtnUpdate")
          : t("antiDefBtnApply");
    headerActionHtml = `<button type="button" class="btn btn-primary gr-quick-btn" data-global-rules-action="apply" ${busy || loading ? "disabled" : ""}>${escapeHtml(busy ? t("antiDefBtnBusy") : label)}</button>`;
  } else if (data && !canApply && canAdopt) {
    const adoptLabel = hasCustomManual ? t("antiDefBtnAdoptCustom") : t("antiDefBtnAdopt");
    headerActionHtml = `<button type="button" class="btn btn-subtle gr-quick-btn" data-global-rules-action="adopt_manual" title="${escapeHtml(t("antiDefAdoptTip"))}" ${busy || loading ? "disabled" : ""}>${escapeHtml(busy ? t("antiDefBtnBusy") : adoptLabel)}</button>`;
  }

  const points = (isZh ? data?.rule_points_zh : data?.rule_points_en) || [];
  const warningText = (code: string): string | null => {
    if (code === "override_shadowing") return t("antiDefWarnOverride");
    if (code === "over_32kib_budget") return t("antiDefWarnBudget");
    if (code === "missing_custom_home") return t("antiDefWarnMissingHome");
    return null;
  };

  const targetsHtml = (data?.targets || [])
    .map((tgt) => {
      const labels = tgt.account_labels.filter(Boolean).join(" / ");
      const warns = (tgt.warnings || [])
        .map(warningText)
        .filter((w): w is string => Boolean(w));
      return `<div class="gr-target">
        <div class="gr-target-top">
          <span class="gr-target-path mono" title="${escapeHtml(tgt.path)}">${escapeHtml(shortenRulePath(tgt.path))}</span>
          ${renderRuleTargetStatusBadge(tgt.status)}
        </div>
        <div class="gr-target-meta">
          ${labels ? `<span>${escapeHtml(labels)}</span>` : ""}
          ${tgt.exists ? `<span class="mono tabular">${escapeHtml(formatRuleFileSize(tgt.size_bytes))}</span>` : ""}
        </div>
        ${warns.map((w) => `<div class="gr-warn">${escapeHtml(w)}</div>`).join("")}
        ${tgt.error ? `<div class="gr-err">${escapeHtml(tgt.error)}</div>` : ""}
      </div>`;
    })
    .join("");

  return `<section class="fg-accordion ${open ? "is-open" : ""}">
    <div class="fg-acc-head">
      <div class="fg-acc-head-left">
        <span class="fg-acc-title">${escapeHtml(t("accAntiDefTitle"))}${helpTip(t("accAntiDefTip"))}</span>
        ${statusPill}
      </div>
      <div class="fg-acc-head-right">
        ${headerActionHtml}
        <button type="button" class="agy-adv-btn ${open ? "is-open" : ""}" data-acc-toggle="rules" aria-expanded="${open}">
          <span>${escapeHtml(open ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
          <span aria-hidden="true">${open ? "▴" : "▾"}</span>
        </button>
      </div>
    </div>
    ${
      open
        ? `<div class="fg-acc-body">
            ${error ? `<div class="gr-err">${escapeHtml(error)}</div>` : ""}
            ${hasConflict ? `<div class="gr-err">${escapeHtml(t("antiDefConflictHint"))}</div>` : ""}
            ${hasCustomManual ? `<div class="gr-warn">${escapeHtml(t("antiDefManualCustomHint"))}</div>` : canAdopt ? `<div class="gr-info-note">${escapeHtml(t("antiDefManualHint"))}</div>` : ""}
            ${
              targetsHtml
                ? `<div class="gr-section-label">${escapeHtml(t("antiDefTargetsTitle"))}</div><div class="gr-list">${targetsHtml}</div>`
                : ""
            }
            ${
              points.length
                ? `<div class="gr-section-label">${escapeHtml(t("antiDefPointsTitle"))}</div>
                   <ul class="gr-points">${points.map((pt) => `<li>${escapeHtml(pt)}</li>`).join("")}</ul>`
                : ""
            }
            <p class="cockpit-micro-desc">${escapeHtml(t("antiDefNewThreadHint"))}</p>
            <div class="gr-actions">
              ${
                canApply
                  ? `<button type="button" class="btn btn-primary" data-global-rules-action="apply" ${busy || loading ? "disabled" : ""}>${escapeHtml(busy ? t("antiDefBtnBusy") : data?.counts.missing ? t("antiDefBtnApply") : t("antiDefBtnUpdate"))}</button>`
                  : ""
              }
              ${
                canAdopt
                  ? `<button type="button" class="btn btn-subtle" data-global-rules-action="adopt_manual" title="${escapeHtml(t("antiDefAdoptTip"))}" ${busy || loading ? "disabled" : ""}>${escapeHtml(hasCustomManual ? t("antiDefBtnAdoptCustom") : t("antiDefBtnAdopt"))}</button>`
                  : ""
              }
              ${
                canRemove
                  ? `<button type="button" class="btn btn-danger" data-global-rules-action="remove" ${busy || loading ? "disabled" : ""}>${escapeHtml(t("antiDefBtnRemove", { n: managedCount }))}</button>`
                  : ""
              }
              <button type="button" class="btn btn-subtle" data-global-rules-action="refresh" ${busy || loading ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("antiDefBtnRefresh"))}</span></button>
            </div>
          </div>`
        : ""
    }
  </section>`;
}

export function renderOrchestrationCockpit(opts: OrchestrationCockpitOpts): string {
  const {
    scope,
    prefs,
    quota = null,
    modelOptions,
    getSupportedEfforts,
    domainProfiles,
    inspectedProfileId = "",
    profileCreatorOpen = false,
    profileCreatorAttached = false,
    agentCreatorAttached = false,
    profileCreatorTemplate = "template_edit",
    profileCreatorBaseId = "software_engineering",
    profileCreatorNameDraft = "",
    profileCreatorSourceDraft = "",
    profileCreatorLaunching = false,
    snapshot,
    accordions,
    includeQuotaPolicies = true,
    globalRules = null,
    globalRulesLoading = false,
    globalRulesBusy = false,
    globalRulesError = null,
    piAgent = null,
    piAgentLoading = false,
    piAgentBusy = false,
    piAgentError = null,
    codexInstallBusy = false,
    codexInstallError = null,
    engines = null,
    engineTesting = false,
    engineTestResult = null,
    customEngineDraft = null,
  } = opts;

  const isDash = scope === "dashboard";
  const isZh = getLang() === "zh";
  const idPrefix = isDash ? "d" : "sb";
  const dataPrefix = isDash ? "orch" : "set";
  const isEnabled = prefs.codex_enabled !== false;
  const profileVal = normalizeDefaultProfile(prefs.default_profile);
  const intensityVal = normalizeCollaborationIntensity(prefs.collaboration_intensity);
  const autonomyVal = normalizeAutonomyLevel(prefs.default_autonomy);
  const overridesMap = normalizeProfileModelOverrides(prefs.profile_model_overrides);

  const renderCodexModelOpts = (selected: string): string => {
    const out: string[] = [];
    const seen = new Set<string>();
    for (const o of modelOptions) {
      seen.add(o.id);
      out.push(`<option value="${escapeHtml(o.id)}" ${o.id === selected ? "selected" : ""}>${escapeHtml(o.label)}</option>`);
    }
    if (selected && !seen.has(selected)) {
      out.unshift(`<option value="${escapeHtml(selected)}" selected>${escapeHtml(selected)}</option>`);
    }
    return out.join("");
  };
  const renderEffortOpts = (efforts: string[], selected: string): string => {
    const list = selected && !efforts.includes(selected) ? [selected, ...efforts] : efforts;
    return list.map((e) => `<option value="${escapeHtml(e)}" ${e === selected ? "selected" : ""}>${escapeHtml(e)}</option>`).join("");
  };

  const builtinIds = prefs.routing_policy?.builtin_profiles || [
    "software_engineering",
    "deep_debugging",
    "research_writing",
    "data_ai_automation",
    "security_audit",
    "general_auto",
  ];
  const availableProfiles: { id: string; label: string; shortLabel: string; obj?: DomainProfilePayload }[] = domainProfiles.length
    ? domainProfiles.map((p) => ({
        id: p.id,
        label: profileDisplayLabel(p.id, p, true),
        shortLabel: profileShortLabel(p.id, p),
        obj: p,
      }))
    : builtinIds.map((id) => ({
        id,
        label: profileDisplayLabel(id),
        shortLabel: profileShortLabel(id),
      }));

  const profileChoices: { id: string; label: string }[] = [
    { id: "auto", label: t("sbProfileAuto") },
    { id: "none", label: t("sbProfileNone") },
    ...availableProfiles.filter((p) => p.id !== "general_auto").map((p) => ({ id: p.id, label: p.label })),
  ];
  if (!profileChoices.some((c) => c.id === profileVal)) {
    profileChoices.push({ id: profileVal, label: profileDisplayLabel(profileVal) });
  }
  const profileOptsHtml = profileChoices
    .map((c) => `<option value="${escapeHtml(c.id)}" ${c.id === profileVal ? "selected" : ""}>${escapeHtml(c.label)}</option>`)
    .join("");

  const topSwitchStrip = isDash
    ? `<div class="cockpit-head-strip">
        <div class="cockpit-switch-pair">
          <span class="cockpit-switch-label">${escapeHtml(t("sbCodexSwitchTitle"))}${helpTip(t("sbCodexSwitchOverviewTip"))}</span>
          <button type="button" class="agy-switch" role="switch" aria-checked="${isEnabled}" aria-label="${escapeHtml(t("sbCodexSwitchTitle"))}" data-orch-enabled="${isEnabled ? "false" : "true"}">
            <span class="agy-switch-thumb"></span>
          </button>
          <span class="pill ${isEnabled ? "pill-ok" : "pill-run"}"><span class="dot"></span>${escapeHtml(isEnabled ? t("sbStatusSwitchOn") : t("sbStatusSwitchOff"))}</span>
        </div>
        <div class="cockpit-view-mini">
          <span class="cockpit-view-k">${escapeHtml(t("sbDefaultViewTitle"))}${helpTip(t("sbDefaultViewHint"))}</span>
          <div class="cockpit-mini-seg" role="group" aria-label="${escapeHtml(t("sbDefaultViewTitle"))}">
            <button type="button" class="cockpit-mini-btn ${prefs.sidebar_default_view !== "session" ? "is-active" : ""}" data-orch-sidebar-view="all">${escapeHtml(t("sbDefaultViewAll"))}</button>
            <button type="button" class="cockpit-mini-btn ${prefs.sidebar_default_view === "session" ? "is-active" : ""}" data-orch-sidebar-view="session">${escapeHtml(t("sbDefaultViewSession"))}</button>
          </div>
        </div>
      </div>`
    : "";

  const effectiveBaseProfId =
    profileCreatorBaseId && availableProfiles.some((p) => p.id === profileCreatorBaseId)
      ? profileCreatorBaseId
      : availableProfiles[0]?.id || "software_engineering";
  const creatorPanelHtml =
    isDash && profileCreatorOpen
      ? `<section class="prof-creator" aria-label="${escapeHtml(t("profCreateTitle"))}">
          <div class="prof-creator-head">
            <span class="prof-creator-title">${ICONS.spark}<span>${escapeHtml(t("profCreateTitle"))}</span></span>
            <button type="button" class="btn btn-subtle cm-mini-btn" id="d-prof-close" aria-label="Close">×</button>
          </div>
          <div class="prof-creator-field">
            <span class="cockpit-row-title">${escapeHtml(t("profTplLabel"))}${helpTip(t("profTplOverviewTip"))}</span>
            <div class="ui-seg" role="group" aria-label="${escapeHtml(t("profTplLabel"))}">
              <button type="button" class="ui-seg-btn ${profileCreatorTemplate === "template_edit" ? "is-active is-ok-tone" : ""}" data-prof-tpl="template_edit" data-opt-tip="${escapeHtml(t("profTplTemplateEditTip"))}">${escapeHtml(t("profTplTemplateEdit"))}</button>
              <button type="button" class="ui-seg-btn ${profileCreatorTemplate === "distill_custom" ? "is-active is-violet-tone" : ""}" data-prof-tpl="distill_custom" data-opt-tip="${escapeHtml(t("profTplDistillCustomTip"))}">${escapeHtml(t("profTplDistillCustom"))}</button>
            </div>
            <p class="cockpit-micro-desc">${escapeHtml(profileCreatorTemplate === "distill_custom" ? t("profTplDistillHint") : t("profTplTemplateHint"))}</p>
          </div>
          ${
            profileCreatorTemplate === "template_edit"
              ? `<div class="prof-creator-field">
                  <label for="d-prof-base">${escapeHtml(t("profTplBaseLabel"))}</label>
                  <select id="d-prof-base" class="orch-select fg-select-styled">
                    ${availableProfiles
                      .map(
                        (p) =>
                          `<option value="${escapeHtml(p.id)}" ${p.id === effectiveBaseProfId ? "selected" : ""}>${escapeHtml(p.label)} (${escapeHtml(p.id)})</option>`,
                      )
                      .join("")}
                  </select>
                </div>`
              : ""
          }
          <div class="prof-creator-field">
            <label for="d-prof-name">${escapeHtml(t("profNameLabel"))}</label>
            <input id="d-prof-name" class="orch-input" type="text" maxlength="60" placeholder="${escapeHtml(t("profNamePh"))}" value="${escapeHtml(profileCreatorNameDraft)}" />
          </div>
          <div class="prof-creator-field">
            <label for="d-prof-source">${escapeHtml(t("profSourceLabel"))}</label>
            <textarea id="d-prof-source" class="orch-input prof-creator-textarea" rows="3" placeholder="${escapeHtml(t("profSourcePh"))}">${escapeHtml(profileCreatorSourceDraft)}</textarea>
          </div>
          <div class="prof-creator-foot">
            <button type="button" class="btn btn-subtle" id="d-prof-copy">${escapeHtml(t("profCopyBtn"))}</button>
            <button type="button" class="btn btn-primary" id="d-prof-launch" ${profileCreatorLaunching ? "disabled" : ""}>${ICONS.bolt}<span>${escapeHtml(profileCreatorLaunching ? t("profLaunchingBtn") : t("profLaunchBtn"))}</span></button>
          </div>
        </section>`
      : "";

  const engineVal: ExecutionEngine = normalizeExecutionEngine(prefs.execution_engine);
  const rawEngines = engines && engines.length > 0 ? engines : piAgent?.engines || null;
  const engineList = resolveEngineCatalog(rawEngines, engineVal);
  const sidebarVisInfo = !isDash
    ? resolveSidebarEngineCatalog(engineList, prefs.sidebar_engine_visibility, engineVal)
    : { visibleEngines: engineList, hiddenIds: new Set<string>(), activeIsHidden: false };
  const selectorEngines = isDash ? engineList : sidebarVisInfo.visibleEngines;
  const selectedEngineObj = engineList.find((e) => e.id === engineVal);
  const engineStatusKnown = Boolean(piAgent || (rawEngines && rawEngines.length > 0));
  const codexRt = piAgent?.codex_runtime;
  const codexStatusPill = piAgentLoading && !codexRt
    ? `<span class="pill">${escapeHtml(t("piStatusLoading"))}</span>`
    : codexRt?.ready
      ? `<span class="pill pill-ok mono">${escapeHtml(codexRt.version ? t("codexRtStatusReadyVer", { ver: codexRt.version }) : t("codexRtStatusReady"))}</span>`
      : codexRt && !codexRt.installed
        ? `<span class="pill pill-err">${escapeHtml(t("codexRtStatusNotInstalled"))}</span>`
        : codexRt && !codexRt.auth_ready
          ? `<span class="pill pill-run">${escapeHtml(t("codexRtStatusNoAuth"))}</span>`
          : `<span class="pill">${escapeHtml(t("piStatusLoading"))}</span>`;
  const piStatusPill = !piAgent
    ? `<span class="pill">${escapeHtml(t("piStatusLoading"))}</span>`
    : piAgent.ready
      ? `<span class="pill pill-ok mono">${escapeHtml(t("piStatusReady", { ver: piAgent.version || piAgent.pinned_version }))}</span>`
      : piAgent.installed && !piAgent.auth?.auth_ready
        ? `<span class="pill pill-run">${escapeHtml(t("piStatusAuthMissing"))}</span>`
        : !piAgent.node_ok
          ? `<span class="pill pill-err">${escapeHtml(t("piStatusNodeMissing"))}</span>`
          : `<span class="pill pill-run">${escapeHtml(t("piStatusNotInstalled"))}</span>`;
  const activeEngineStatusPill =
    engineVal === "codex"
      ? codexStatusPill
      : engineVal === "pi"
        ? piStatusPill
        : renderExternalEngineStatusPill(selectedEngineObj, piAgentLoading && !engineStatusKnown);

  const engineActionBtnHtml = isDash
    ? `<button type="button" class="prof-create-btn" data-open-agents-page data-opt-tip="${escapeHtml(t("engManagePageBtnTip"))}">${escapeHtml(t("engManagePageBtn"))}</button>`
    : `<button type="button" class="prof-create-btn${agentCreatorAttached ? " is-attached" : ""}" data-agent-open-creator="sidebar" aria-pressed="${String(agentCreatorAttached)}" data-opt-tip="${escapeHtml(agentCreatorAttached ? t("agentCapsuleBtnAttachedTip") : t("agentCapsuleBtnSidebarTip"))}">${escapeHtml(agentCreatorAttached ? t("agentCapsuleBtnAttached") : t("agentCapsuleBtnShort"))}</button>`;

  const coreLayerHtml = `<div class="cockpit-core">
    <div class="cockpit-row">
      <div class="cockpit-row-head">
        <span class="cockpit-row-title">${escapeHtml(t("sbEngineTitle"))}${helpTip(t("sbEngineOverviewTip"))}</span>
        <div class="pi-engine-head-right">
          ${activeEngineStatusPill}
          ${engineActionBtnHtml}
        </div>
      </div>
      ${renderEngineSelectorGrid({
        dataPrefix,
        selectedEngine: engineVal,
        engines: selectorEngines,
        statusKnown: engineStatusKnown,
        hiddenIds: isDash ? undefined : sidebarVisInfo.hiddenIds,
      })}
      ${
        !isDash && engineVal === "codex" && codexRt && !codexRt.installed
          ? `<div class="codex-rt-panel">
              ${codexInstallBusy ? `<div class="gr-info-note">${escapeHtml(t("codexRtInstallingHint"))}</div>` : ""}
              ${codexRt.can_setup === false ? `<div class="gr-err">${escapeHtml(t("codexRtNpmMissingHint"))}</div>` : ""}
              ${codexInstallError ? `<div class="gr-err">${escapeHtml(codexInstallError)}</div>` : ""}
              <div class="gr-actions">
                <button type="button" class="btn btn-primary" data-codex-runtime-action="install" ${codexRt.can_setup === false ? `data-opt-tip="${escapeHtml(t("codexRtNpmMissingHint"))}"` : ""} ${codexInstallBusy || piAgentLoading || codexRt.can_setup === false ? "disabled" : ""}>${ICONS.bolt}<span>${escapeHtml(codexInstallBusy ? t("codexRtBtnInstalling") : t("codexRtBtnInstall"))}</span></button>
                <button type="button" class="btn btn-subtle" data-codex-runtime-action="copy_install" ${codexInstallBusy ? "disabled" : ""}>${ICONS.copy}<span>${escapeHtml(t("codexRtBtnCopyInstall"))}</span></button>
              </div>
            </div>`
          : ""
      }
    </div>

    <div class="cockpit-row">
      <div class="cockpit-row-head">
        <span class="cockpit-row-title">${escapeHtml(t("sbProfileTitle"))}${helpTip(t("sbProfileDesc"))}</span>
        <button type="button" class="prof-create-btn${!isDash && profileCreatorAttached ? " is-attached" : ""}" data-prof-open-creator="${isDash ? "dashboard" : "sidebar"}" aria-pressed="${!isDash ? String(profileCreatorAttached) : String(profileCreatorOpen)}" data-opt-tip="${escapeHtml(isDash ? t("profCreateBtnTip") : profileCreatorAttached ? t("profCreateBtnAttachedTip") : t("profCreateBtnSidebarTip"))}">${escapeHtml(isDash ? t("profCreateBtn") : profileCreatorAttached ? t("profCreateBtnAttached") : t("profCreateBtnShort"))}</button>
      </div>
      <select id="${idPrefix}-default-profile" class="${isDash ? "orch-select" : "sb-select"} fg-select-styled">${profileOptsHtml}</select>
      ${creatorPanelHtml}
    </div>

    <div class="cockpit-row">
      <div class="cockpit-row-head">
        <span class="cockpit-row-title">${escapeHtml(t("sbIntensityTitle"))}${helpTip(t("sbIntensityOverviewTip"))}</span>
      </div>
      <div class="ui-seg is-3col">
        <button type="button" class="ui-seg-btn ${intensityVal === "light" ? "is-active is-ok-tone" : ""}" data-${dataPrefix}-intensity="light" data-opt-tip="${escapeHtml(t("sbIntensityLightDesc"))}">${escapeHtml(t("sbIntensityLight"))}</button>
        <button type="button" class="ui-seg-btn ${intensityVal === "standard" ? "is-active" : ""}" data-${dataPrefix}-intensity="standard" data-opt-tip="${escapeHtml(t("sbIntensityStandardDesc"))}">${escapeHtml(t("sbIntensityStandard"))}</button>
        <button type="button" class="ui-seg-btn ${intensityVal === "strict" ? "is-active is-violet-tone" : ""}" data-${dataPrefix}-intensity="strict" data-opt-tip="${escapeHtml(t("sbIntensityStrictDesc"))}">${escapeHtml(t("sbIntensityStrict"))}</button>
      </div>
    </div>

    <div class="cockpit-row">
      <div class="cockpit-row-head">
        <span class="cockpit-row-title">${escapeHtml(t("sbAutonomyTitle"))}${helpTip(t("sbAutonomyOverviewTip"))}</span>
      </div>
      <div class="ui-seg is-3col">
        <button type="button" class="ui-seg-btn ${autonomyVal === "autopilot" ? "is-active is-violet-tone" : ""}" data-${dataPrefix}-autonomy="autopilot" data-opt-tip="${escapeHtml(t("sbAutonomyAutopilotDesc"))}">${escapeHtml(t("sbAutonomyAutopilot"))}</button>
        <button type="button" class="ui-seg-btn ${autonomyVal === "checkpoint" ? "is-active" : ""}" data-${dataPrefix}-autonomy="checkpoint" data-opt-tip="${escapeHtml(t("sbAutonomyCheckpointDesc"))}">${escapeHtml(t("sbAutonomyCheckpoint"))}</button>
        <button type="button" class="ui-seg-btn ${autonomyVal === "copilot" ? "is-active" : ""}" data-${dataPrefix}-autonomy="copilot" data-opt-tip="${escapeHtml(t("sbAutonomyCopilotDesc"))}">${escapeHtml(t("sbAutonomyCopilot"))}</button>
      </div>
    </div>
    ${includeQuotaPolicies ? renderExhaustedControl(scope, prefs) : ""}
    ${includeQuotaPolicies ? renderElasticityControl(scope, prefs) : ""}
  </div>`;

  // Accordion 1: Selection-only Three-Stage Agent & Connected-Model Pipeline (Design -> Develop -> Verify)
  const isAutoProfile = profileVal === "auto";
  const isNoProfile = profileVal === "none";
  const effectiveInspectedId = isAutoProfile
    ? "software_engineering"
    : isNoProfile
      ? "none"
      : profileVal;
  const inspectedProfileObj = isNoProfile
    ? null
    : domainProfiles.find((p) => p.id === effectiveInspectedId) || null;
  const inspectedOverride = overridesMap[effectiveInspectedId] || {};
  const hasProfileOverride = Object.keys(inspectedOverride).length > 0;
  const wf = resolveEffectiveTwoStage(inspectedProfileObj, inspectedOverride);
  const selCls = isDash ? "orch-select" : "sb-select";

  const stageBindings = normalizeStageBindings(prefs.stage_bindings);
  const hasStageBindingOverride = Object.keys(stageBindings).length > 0;
  const defaultEngineLabel = engineDisplayLabel(engineVal, engineList);
  const effSummary = resolveEffectiveStageSummary(prefs, wf, quota);

  const resolveStageUi = (stage: StageKey) => {
    const bound = stageBindings[stage];
    const effectiveEngineId = bound?.engine_id || engineVal;
    const engObj = engineList.find((e) => e.id === effectiveEngineId) || null;
    const isCodexPool = !isIndependentEngine(effectiveEngineId, engineList);
    const defaultCodexModel =
      stage === "plan"
        ? effSummary.isManual
          ? effSummary.model
          : wf.design.codex_model
        : stage === "execute"
          ? effSummary.isManual
            ? effSummary.model
            : wf.delivery.codex_model
          : effSummary.isManual
            ? effSummary.model
            : wf.delivery.review_codex_model;
    const defaultCodexEffort =
      stage === "plan" ? effSummary.design : stage === "execute" ? effSummary.develop : effSummary.verify;
    const boundModel = bound?.model || "";
    const boundEffort = bound?.reasoning_effort || "";
    const effectiveModel = isCodexPool ? boundModel || defaultCodexModel : boundModel || engObj?.default_model || "";
    const effectiveEffort = isCodexPool ? boundEffort || defaultCodexEffort : boundEffort;
    const usesCustomProvider = isCodexPool && isCustomProviderModel(effectiveModel);
    const customModels = isCodexPool && Array.isArray(engObj?.custom_models) ? engObj.custom_models : [];
    const modelSupported = isCodexPool || engObj?.capabilities?.model_selection !== false;
    const effortOptions = usesCustomProvider
      ? ["low", "medium", "high", "xhigh", "max"]
      : isCodexPool
        ? getSupportedEfforts(effectiveModel)
        : Array.isArray(engObj?.supported_efforts) && engObj.supported_efforts.length > 0
          ? engObj.supported_efforts
          : engObj?.capabilities?.reasoning_effort
            ? ["low", "medium", "high", "xhigh", "max"]
            : [];
    const effortSupported = effortOptions.length > 0;
    const connectedModels = Array.isArray(engObj?.models) ? engObj.models : [];
    const boundModelUnrecognized =
      !isCodexPool &&
      Boolean(boundModel) &&
      engObj?.model_selection_mode === "selected" &&
      !connectedModels.includes(boundModel);
    return {
      stage,
      bound,
      effectiveEngineId,
      engObj,
      isCodexPool,
      usesCustomProvider,
      customModels,
      defaultCodexModel,
      defaultCodexEffort,
      boundModel,
      boundEffort,
      boundModelUnrecognized,
      effectiveModel,
      effectiveEffort,
      modelSupported,
      effortOptions,
      effortSupported,
    };
  };

  const renderStageEngineOpts = (stage: StageKey, selectedBoundEngineId: string): string => {
    const out = [
      `<option value="" ${!selectedBoundEngineId ? "selected" : ""}>${escapeHtml(t("stageEngineFollowDefault", { name: defaultEngineLabel }))}</option>`,
    ];
    for (const eng of engineList) {
      const isHiddenInSidebar = !isDash && sidebarVisInfo.hiddenIds.has(eng.id);
      if (isHiddenInSidebar && eng.id !== selectedBoundEngineId) continue;
      const needWrite = stage === "execute";
      const missingCap = needWrite ? eng.capabilities?.workspace_write === false : eng.capabilities?.read_only === false;
      const disabled = !eng.enabled || missingCap;
      const hiddenSuffix = isHiddenInSidebar ? ` (${t("sbEngineHiddenTag")})` : "";
      const capSuffix = !eng.enabled
        ? ` (${t("agentsDisabledBadge")})`
        : missingCap
          ? needWrite
            ? t("stageCapNoWriteTag")
            : t("stageCapNoReadTag")
          : "";
      const lbl = (isZh ? eng.name_zh || eng.name : eng.name) + hiddenSuffix + capSuffix;
      out.push(
        `<option value="${escapeHtml(eng.id)}" ${eng.id === selectedBoundEngineId ? "selected" : ""} ${disabled && eng.id !== selectedBoundEngineId ? "disabled" : ""}>${escapeHtml(lbl)}</option>`,
      );
    }
    return out.join("");
  };

  const renderStageModelOpts = (info: ReturnType<typeof resolveStageUi>): string => {
    if (!info.modelSupported) {
      return `<option value="" selected>${escapeHtml(t("stageModelUnsupported"))}</option>`;
    }
    if (info.isCodexPool) {
      const customList = info.customModels || [];
      if (!customList.length && !info.usesCustomProvider) {
        return renderCodexModelOpts(info.effectiveModel);
      }
      const seenPool = new Set<string>();
      const poolOpts: string[] = [];
      for (const o of modelOptions) {
        seenPool.add(o.id);
        poolOpts.push(`<option value="${escapeHtml(o.id)}" ${o.id === info.effectiveModel ? "selected" : ""}>${escapeHtml(o.label)}</option>`);
      }
      const customOpts: string[] = [];
      const seenCustom = new Set<string>();
      for (const cm of customList) {
        if (!cm || seenCustom.has(cm)) continue;
        seenCustom.add(cm);
        customOpts.push(`<option value="${escapeHtml(cm)}" ${cm === info.effectiveModel ? "selected" : ""}>${escapeHtml(cm)}</option>`);
      }
      if (info.effectiveModel && info.usesCustomProvider && !seenCustom.has(info.effectiveModel)) {
        customOpts.unshift(`<option value="${escapeHtml(info.effectiveModel)}" selected>${escapeHtml(info.effectiveModel)}</option>`);
      } else if (info.effectiveModel && !info.usesCustomProvider && !seenPool.has(info.effectiveModel)) {
        poolOpts.unshift(`<option value="${escapeHtml(info.effectiveModel)}" selected>${escapeHtml(info.effectiveModel)}</option>`);
      }
      const parts: string[] = [];
      if (poolOpts.length) {
        parts.push(`<optgroup label="${escapeHtml(t("stageModelsGroupPool"))}">${poolOpts.join("")}</optgroup>`);
      }
      if (customOpts.length) {
        parts.push(`<optgroup label="${escapeHtml(t("stageModelsGroupCustom"))}">${customOpts.join("")}</optgroup>`);
      }
      return parts.join("");
    }
    const connected = Array.isArray(info.engObj?.models) ? info.engObj.models : [];
    const strictSelected = info.engObj?.model_selection_mode === "selected";
    const defaultSuffix = info.engObj?.default_model ? ` (${info.engObj.default_model})` : "";
    const boundAllowed = !strictSelected || !info.boundModel || connected.includes(info.boundModel);
    const out = [
      `<option value="" ${!info.boundModel || !boundAllowed ? "selected" : ""}>${escapeHtml(t("stageModelFollowDefault") + defaultSuffix)}</option>`,
    ];
    const seen = new Set<string>();
    for (const m of connected) {
      seen.add(m);
      out.push(`<option value="${escapeHtml(m)}" ${m === info.boundModel ? "selected" : ""}>${escapeHtml(m)}</option>`);
    }
    if (info.boundModel && !seen.has(info.boundModel) && !strictSelected) {
      out.push(`<option value="${escapeHtml(info.boundModel)}" selected>${escapeHtml(info.boundModel)}</option>`);
    }
    return out.join("");
  };

  const renderStageEffortOpts = (info: ReturnType<typeof resolveStageUi>): string => {
    if (!info.effortSupported) {
      return `<option value="" selected>${escapeHtml(t("stageEffortUnsupported"))}</option>`;
    }
    if (info.isCodexPool) {
      return renderEffortOpts(info.effortOptions, info.effectiveEffort);
    }
    const out = [
      `<option value="" ${!info.boundEffort ? "selected" : ""}>${escapeHtml(t("stageEffortFollowDefault"))}</option>`,
    ];
    const list = info.boundEffort && !info.effortOptions.includes(info.boundEffort)
      ? [info.boundEffort, ...info.effortOptions]
      : info.effortOptions;
    for (const e of list) {
      out.push(`<option value="${escapeHtml(e)}" ${e === info.boundEffort ? "selected" : ""}>${escapeHtml(e)}</option>`);
    }
    return out.join("");
  };

  const lightSkipsSecondReview = intensityVal === "light" && effectiveInspectedId !== "security_audit";
  const agyRec = parseAgyRecommendation(wf.design.agy_model);
  const agyRoleNote = isZh ? wf.design.draft_task_zh : wf.design.draft_task_en;

  const planUi = resolveStageUi("plan");
  const execUi = resolveStageUi("execute");
  const reviewUi = resolveStageUi("review");

  const shortStageTag = (info: ReturnType<typeof resolveStageUi>): string => {
    const eTag = info.effectiveEngineId === "codex" ? "Codex" : engineShortBadgeLabel(info.effectiveEngineId, engineList) || info.effectiveEngineId;
    const mTag = info.effectiveModel ? info.effectiveModel.replace(/^gpt-/i, "") : "default";
    return `${eTag}:${mTag}`;
  };
  const allCodexPoolNoStage =
    !hasStageBindingOverride && planUi.isCodexPool && execUi.isCodexPool && reviewUi.isCodexPool;
  const summaryChip = allCodexPoolNoStage
    ? `${effSummary.model.replace(/^gpt-/i, "")} · ${effSummary.design}/${effSummary.develop}/${effSummary.verify}${effSummary.isManual ? " (manual)" : effSummary.isElasticTrimmed ? " ⚡" : ""}`
    : `${shortStageTag(planUi)} · ${shortStageTag(execUi)} · ${shortStageTag(reviewUi)}`;
  const headerProfileBadge = isAutoProfile
    ? t("twoStageAutoMatchPill")
    : isNoProfile
      ? t("sbProfileNoneShort")
      : profileShortLabel(effectiveInspectedId, inspectedProfileObj);

  const stage1Title = (isZh ? wf.design.title_zh : wf.design.title_en) || t("stageLabelDesign");
  const auditTaskLabel = isZh ? wf.design.audit_task_zh : wf.design.audit_task_en;
  const stage2Title = (isZh ? wf.delivery.develop_title_zh : wf.delivery.develop_title_en) || t("stageLabelDevelop");
  const execTaskLabel = isZh ? wf.delivery.execute_task_zh : wf.delivery.execute_task_en;
  const stage3Title = (isZh ? wf.delivery.verify_title_zh : wf.delivery.verify_title_en) || t("stageLabelVerify");
  const reviewTaskLabel = isZh ? wf.delivery.review_task_zh : wf.delivery.review_task_en;

  const renderStageRowControls = (
    info: ReturnType<typeof resolveStageUi>,
    stageTitle: string,
    legacyModelKey: "design_codex_model" | "execute_codex_model" | "review_codex_model",
    legacyEffortKey: "design_codex_effort" | "execute_codex_effort" | "review_codex_effort",
  ): string => {
    const isBound = Boolean(info.bound);
    const engineSelectCls = `${selCls} fg-select-styled ${info.bound?.engine_id ? "is-override" : ""}`;
    const modelSelectCls = `${selCls} fg-select-styled mono ${info.boundModel || inspectedOverride[legacyModelKey] ? "is-override" : ""}`;
    const effortSelectCls = `${selCls} fg-select-styled mono ${info.boundEffort || inspectedOverride[legacyEffortKey] ? "is-override" : ""}`;
    const manualLocked = info.isCodexPool && prefs.mode === "manual" && !isBound;
    return `<div class="ts-controls-3">
      <div class="ts-ctrl-field">
        <span class="ts-ctrl-label">${escapeHtml(t("stageLabelEngine"))}</span>
        <select class="${engineSelectCls}" data-stage-engine="${info.stage}" aria-label="${escapeHtml(stageTitle)} ${escapeHtml(t("stageLabelEngine"))}">${renderStageEngineOpts(info.stage, info.bound?.engine_id || "")}</select>
      </div>
      <div class="ts-ctrl-field">
        <span class="ts-ctrl-label">${escapeHtml(t("stageLabelModel"))}</span>
        <select class="${modelSelectCls}" data-stage-model="${info.stage}" data-stage-eff-engine="${escapeHtml(info.effectiveEngineId)}" data-prof-ov-pid="${escapeHtml(effectiveInspectedId)}" data-prof-ov-key="${legacyModelKey}" aria-label="${escapeHtml(stageTitle)} ${escapeHtml(t("stageLabelModel"))}" ${!info.modelSupported || manualLocked ? "disabled" : ""}>${renderStageModelOpts(info)}</select>
      </div>
      <div class="ts-ctrl-field">
        <span class="ts-ctrl-label">${escapeHtml(t("stageLabelEffort"))}</span>
        <select class="${effortSelectCls}" data-stage-effort="${info.stage}" data-stage-eff-engine="${escapeHtml(info.effectiveEngineId)}" data-prof-ov-pid="${escapeHtml(effectiveInspectedId)}" data-prof-ov-key="${legacyEffortKey}" aria-label="${escapeHtml(stageTitle)} ${escapeHtml(t("stageLabelEffort"))}" ${!info.effortSupported || manualLocked ? "disabled" : ""}>${renderStageEffortOpts(info)}</select>
      </div>
    </div>${
      info.boundModelUnrecognized
        ? `<div class="ts-stale-warn" role="status">
            <span>${escapeHtml(t("stageModelUnrecognizedWarn", { model: info.boundModel }))}</span>
            <button type="button" class="tibo-link-btn" data-stage-model-clear="${info.stage}">${escapeHtml(t("stageModelClearBtn"))}</button>
          </div>`
        : ""
    }`;
  };

  const stageEngineTag = (info: ReturnType<typeof resolveStageUi>): string => {
    const fullLabel = engineDisplayLabel(info.effectiveEngineId, engineList);
    const shortLabel =
      info.effectiveEngineId === "codex"
        ? "Codex"
        : engineShortBadgeLabel(info.effectiveEngineId, engineList) || fullLabel;
    return `<span class="ts-stage-agent-tag" title="${escapeHtml(fullLabel)}">${renderAgentIcon(info.effectiveEngineId, { size: "xs", label: fullLabel })}<span>${escapeHtml(shortLabel)}</span></span>`;
  };

  const stageAuthPill = (info: ReturnType<typeof resolveStageUi>): string => {
    if (info.usesCustomProvider) {
      return `<span class="pill pill-ok" title="${escapeHtml(t("agentsAuthCustomApiNote"))}">${escapeHtml(t("agentsAuthCustomApiShort"))}</span>`;
    }
    return `<span class="pill ${info.isCodexPool ? "pill-info" : ""}" title="${escapeHtml(
      info.isCodexPool
        ? t("agentsAuthPoolNote")
        : t("agentsAuthIndepNote", { name: engineDisplayLabel(info.effectiveEngineId, engineList) }),
    )}">${escapeHtml(info.isCodexPool ? t("agentsAuthPoolShort") : t("agentsAuthIndepShort"))}</span>`;
  };

  const threeStageBodyHtml = `<div class="ts-wrap">
    <div class="ts-agy-rec" role="note" aria-label="${escapeHtml(t("twoStageAgyRecTitle"))}">
      <div class="ts-agy-rec-top">
        <div class="ts-agy-rec-left">
          <span class="ts-agy-rec-kicker">${ICONS.spark}<span>${escapeHtml(t("twoStageAgyRecTitle"))}</span></span>
          <span class="ts-agy-rec-model">${escapeHtml(agyRec.hasExplicitEffort ? agyRec.model : agyRec.raw)}</span>
          ${agyRec.hasExplicitEffort ? `<span class="ts-agy-rec-effort">${escapeHtml(t("twoStageAgyEffortSuffix", { effort: agyRec.effort }))}</span>` : ""}
        </div>
      </div>
      <div class="ts-agy-rec-role">${escapeHtml(agyRoleNote)}</div>
    </div>

    <p class="cockpit-micro-desc">${escapeHtml(t("stageRoutingSub"))}</p>

    <div class="ts-pipeline">
      <div class="ts-stage-card">
        <div class="ts-stage-head">
          <span class="ts-stage-title">
            <span class="ts-stage-num">01</span>
            <span>${escapeHtml(stage1Title)}</span>
            <span class="ts-stage-sub">· ${escapeHtml(auditTaskLabel)}</span>
          </span>
          <div class="agents-hub-actions">
            ${stageEngineTag(planUi)}
            ${stageAuthPill(planUi)}
          </div>
        </div>
        ${renderStageRowControls(planUi, stage1Title, "design_codex_model", "design_codex_effort")}
      </div>

      <div class="ts-stage-card">
        <div class="ts-stage-head">
          <span class="ts-stage-title">
            <span class="ts-stage-num is-stage2">02</span>
            <span>${escapeHtml(stage2Title)}</span>
            <span class="ts-stage-sub">· ${escapeHtml(execTaskLabel)}</span>
          </span>
          <div class="agents-hub-actions">
            ${stageEngineTag(execUi)}
            ${stageAuthPill(execUi)}
            ${wf.delivery.execute_owner === "antigravity" ? `<span class="pill pill-ok">${escapeHtml(t("twoStageOwnerAgyHint"))}</span>` : ""}
          </div>
        </div>
        ${renderStageRowControls(execUi, stage2Title, "execute_codex_model", "execute_codex_effort")}
      </div>

      <div class="ts-stage-card ${lightSkipsSecondReview ? "is-dimmed" : ""}">
        <div class="ts-stage-head">
          <span class="ts-stage-title">
            <span class="ts-stage-num is-stage3">03</span>
            <span>${escapeHtml(stage3Title)}</span>
            <span class="ts-stage-sub">· ${escapeHtml(reviewTaskLabel)}</span>
          </span>
          <div class="agents-hub-actions">
            ${stageEngineTag(reviewUi)}
            ${stageAuthPill(reviewUi)}
            ${lightSkipsSecondReview ? `<span class="pill pill-run">${escapeHtml(t("twoStageLightSkipHint"))}</span>` : ""}
          </div>
        </div>
        ${renderStageRowControls(reviewUi, stage3Title, "review_codex_model", "review_codex_effort")}
      </div>
    </div>

    ${
      isAutoProfile || isNoProfile || hasProfileOverride || hasStageBindingOverride
        ? `<div class="ts-foot">
            <span class="ts-hybrid-note">${escapeHtml(
              isAutoProfile
                ? t("twoStageAutoPreviewHint")
                : isNoProfile
                  ? t("twoStageNoneHint")
                  : t("twoStageAgyHybridNote"),
            )}</span>
            <div class="agents-hub-actions">
              ${
                hasStageBindingOverride
                  ? `<button type="button" class="tibo-link-btn" data-stage-bindings-reset>${escapeHtml(t("stageResetAllBtn"))}</button>`
                  : ""
              }
              ${
                hasProfileOverride
                  ? `<button type="button" class="tibo-link-btn" data-prof-ov-reset="${escapeHtml(effectiveInspectedId)}">${escapeHtml(t("twoStageResetBtn"))}</button>`
                  : ""
              }
            </div>
          </div>`
        : ""
    }
  </div>`;

  const modelAccordion = `<section class="fg-accordion ${accordions.model ? "is-open" : ""}">
    <div class="fg-acc-head">
      <div class="fg-acc-head-left">
        <span class="fg-acc-title">${escapeHtml(t("accModelTitle"))}</span>
        <span class="pill intel-pill-violet">${escapeHtml(headerProfileBadge)}${hasProfileOverride || hasStageBindingOverride ? ` · ${escapeHtml(t("twoStageOverrideTag"))}` : ""}</span>
        <span class="pill intel-pill-accent mono cm-summary-pill" title="${escapeHtml(summaryChip)}">${escapeHtml(summaryChip)}</span>
      </div>
      <div class="fg-acc-head-right">
        <button type="button" class="agy-adv-btn ${accordions.model ? "is-open" : ""}" data-acc-toggle="model" aria-expanded="${accordions.model}">
          <span>${escapeHtml(accordions.model ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
          <span aria-hidden="true">${accordions.model ? "▴" : "▾"}</span>
        </button>
      </div>
    </div>
    ${accordions.model ? `<div class="fg-acc-body">${threeStageBodyHtml}</div>` : ""}
  </section>`;

  // Accordion 2 (Dashboard only): Domain Profiles Library & Routing Rules
  const qs = snapshot?.stats?.quality_summary;
  const firstPassLabel = qs?.first_pass_rate !== null && qs?.first_pass_rate !== undefined ? `${qs.first_pass_rate}%` : "—";
  const maxFiles = prefs.routing_policy?.simple_gate?.max_files ?? 2;
  const maxLines = prefs.routing_policy?.simple_gate?.max_changed_lines ?? 80;
  const policyVer = prefs.routing_policy?.policy_version || "v3";
  const profileCount = domainProfiles.length || 6;

  const profilesAccordion = isDash
    ? `<section class="fg-accordion ${accordions.profiles ? "is-open" : ""}">
        <div class="fg-acc-head">
          <div class="fg-acc-head-left">
            <span class="fg-acc-title">${escapeHtml(t("accProfilesTitle"))}</span>
            <span class="pill intel-pill-violet mono">${escapeHtml(t("accProfilesCount", { n: profileCount }))}</span>
            <span class="pill pill-info mono">${escapeHtml(policyVer)}</span>
          </div>
          <div class="fg-acc-head-right">
            <button type="button" class="agy-adv-btn ${accordions.profiles ? "is-open" : ""}" data-acc-toggle="profiles" aria-expanded="${accordions.profiles}">
              <span>${escapeHtml(accordions.profiles ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
              <span aria-hidden="true">${accordions.profiles ? "▴" : "▾"}</span>
            </button>
          </div>
        </div>
        ${
          accordions.profiles
            ? `<div class="fg-acc-body">
                <div class="routing-rule-box">
                  <div class="routing-rule-head">
                    <span>${escapeHtml(t("trackPolicyTitle"))}</span>
                    <span class="pill pill-info mono">${escapeHtml(policyVer)}</span>
                  </div>
                  <div>${escapeHtml(t("trackSimpleRule", { files: maxFiles, lines: maxLines }))}</div>
                  <div>${escapeHtml(t("trackComplexRule", { nextFiles: maxFiles + 1, lines: maxLines }))}</div>
                </div>
                <div class="quality-metrics-row">
                  <div class="quality-metric-tile">
                    <span class="quality-metric-k">${escapeHtml(t("v3QualityFirstPass"))}</span>
                    <span class="quality-metric-v ${qs?.first_pass_rate !== null && qs?.first_pass_rate !== undefined ? (qs.first_pass_rate >= 70 ? "is-ok" : "is-warn") : ""}">${escapeHtml(firstPassLabel)}</span>
                  </div>
                  <div class="quality-metric-tile">
                    <span class="quality-metric-k">${escapeHtml(t("v3QualityReviews"))}</span>
                    <span class="quality-metric-v">${qs?.total_reviews ?? 0}</span>
                  </div>
                  <div class="quality-metric-tile">
                    <span class="quality-metric-k">${escapeHtml(t("v3QualityWaveCalls"))}</span>
                    <span class="quality-metric-v">${qs?.wave_calls ?? 0}</span>
                  </div>
                </div>
                <div class="profile-list">
                  ${domainProfiles
                    .map((p) => {
                      const pWf = resolveEffectiveTwoStage(p, overridesMap[p.id]);
                      const metaSummary = `${pWf.design.codex_model.replace(/^gpt-/i, "")} ${pWf.design.codex_effort}/${pWf.delivery.codex_effort}/${pWf.delivery.review_codex_effort}`;
                      return `<div class="profile-row">
                        <div class="profile-row-main">
                          <span class="profile-row-id">${escapeHtml(profileDisplayLabel(p.id, p))}</span>
                          <span class="profile-row-meta mono">${escapeHtml(metaSummary)}</span>
                        </div>
                        ${
                          p.builtin
                            ? `<span class="pill pill-info">${escapeHtml(t("sbProfileBuiltinBadge"))}</span>`
                            : `<button type="button" class="btn btn-subtle profile-del-btn" data-delete-profile="${escapeHtml(p.id)}">${escapeHtml(t("v3DeleteProfileBtn"))}</button>`
                        }
                      </div>`;
                    })
                    .join("")}
                </div>
                <div class="profile-editor-foot">
                  <button type="button" class="prof-create-btn" data-prof-open-creator="dashboard">${escapeHtml(t("profCreateBtn"))}</button>
                </div>
              </div>`
            : ""
        }
      </section>`
    : "";

  return `${topSwitchStrip}${coreLayerHtml}<div class="cockpit-accordions">${modelAccordion}${profilesAccordion}</div>`;
}

export function renderOverviewIntelligenceCard(snapshot: TelemetrySnapshot): string {
  const qs = snapshot.stats.quality_summary;
  const profiles = snapshot.stats.by_profile || [];
  const activeWaves = snapshot.active_waves || [];
  const firstPass = qs?.first_pass_rate;
  const firstPassStr = firstPass !== null && firstPass !== undefined ? `${firstPass}%` : "—";
  const maxProfCalls = Math.max(1, ...profiles.map((p) => p.calls));

  const wavesHtml = activeWaves.length
    ? activeWaves
        .map((w) => {
          const pct = w.aggregated.total_count > 0 ? Math.round((100 * w.aggregated.completed_count) / w.aggregated.total_count) : 0;
          return `<div class="wave-mini-card">
            <div class="wave-mini-head">
              <span class="mono">${escapeHtml(t("overviewActiveWavesLabel"))} · ${escapeHtml(w.wave_id.slice(0, 12))}</span>
              <span class="mono tabular">${w.aggregated.completed_count}/${w.aggregated.total_count} (${pct}%)</span>
            </div>
            <div class="wave-mini-track"><div class="wave-mini-fill" style="width:${pct}%"></div></div>
          </div>`;
        })
        .join("")
    : "";

  const blockersHtml =
    qs?.top_blocker_categories?.length
      ? `<div class="quality-blockers-row">
          <span>${escapeHtml(t("v3QualityTopBlockers"))}:</span>
          ${qs.top_blocker_categories
            .slice(0, 3)
            .map((b) => `<span class="pill pill-run mono">${escapeHtml(b.category)} ×${b.count}</span>`)
            .join("")}
        </div>`
      : "";

  const distHtml = profiles.length
    ? `<div class="profile-dist-list">
        ${profiles
          .slice(0, 5)
          .map((p) => {
            const rate = p.calls > 0 ? Math.round((100 * p.completed) / p.calls) : 0;
            return `<div class="profile-dist-row">
              <div class="profile-dist-head">
                <span class="profile-dist-name">${escapeHtml(profileDisplayLabel(p.profile_id))}</span>
                <span class="profile-dist-val mono tabular">${p.calls} · ${rate}%</span>
              </div>
              <div class="bar-track"><div class="bar-fill" style="width:${Math.round((100 * p.calls) / maxProfCalls)}%"></div></div>
            </div>`;
          })
          .join("")}
      </div>`
    : `<p class="notice">${escapeHtml(t("overviewNoProfileData"))}</p>`;

  return `<section class="fg-shell section">
    <div class="section-head">
      <span class="section-title">${ICONS.spark}<h2>${escapeHtml(t("overviewIntelTitle"))}</h2></span>
      <span class="pill intel-pill-violet mono">v3</span>
    </div>
    ${wavesHtml}
    <div class="quality-metrics-row">
      <div class="quality-metric-tile">
        <span class="quality-metric-k">${escapeHtml(t("v3QualityFirstPass"))}</span>
        <span class="quality-metric-v ${firstPass !== null && firstPass !== undefined ? (firstPass >= 70 ? "is-ok" : "is-warn") : ""}">${escapeHtml(firstPassStr)}</span>
      </div>
      <div class="quality-metric-tile">
        <span class="quality-metric-k">${escapeHtml(t("v3QualityReviews"))}</span>
        <span class="quality-metric-v">${qs?.total_reviews ?? 0}</span>
      </div>
      <div class="quality-metric-tile">
        <span class="quality-metric-k">${escapeHtml(t("v3QualityWaveCalls"))}</span>
        <span class="quality-metric-v">${qs?.wave_calls ?? 0}</span>
      </div>
    </div>
    ${blockersHtml}
    ${distHtml}
  </section>`;
}

export function renderSidebarReadyCard(opts: {
  codexEnabled: boolean;
  quotaUnavailable: boolean;
  prefs: UserPrefsPayload;
  quota?: QuotaPayload | null;
  domainProfiles?: DomainProfilePayload[];
  engines?: EngineSummaryPayload[] | null;
  busy?: boolean;
}): string {
  const { codexEnabled, quotaUnavailable, prefs, quota = null, domainProfiles = [], engines = null, busy = false } = opts;
  const engId = normalizeExecutionEngine(prefs.execution_engine);
  const independent = isIndependentEngine(engId, engines);
  const usesCodexPool = isAnyStageCodexPool(prefs, engines);
  const noQuotaPill = usesCodexPool && quotaUnavailable
    ? `<span class="pill pill-warn">${escapeHtml(t("sbStatusSwitchQuotaUnavailable"))}</span>`
    : "";
  if (!codexEnabled) {
    return `<div class="sb-ready-card is-off">
      <div class="sb-ready-actions" style="justify-content:space-between;">
        <button type="button" class="btn btn-primary sb-ready-enable-btn" id="sb-quick-enable-codex" ${busy ? "disabled" : ""}>${ICONS.bolt}<span>${escapeHtml(t("sbQuickEnableBtn"))}</span></button>
        <div class="sb-ready-meta" style="margin-left:auto;">
          ${noQuotaPill}
          <span class="pill intel-pill-violet mono">v3</span>
        </div>
      </div>
    </div>`;
  }
  const profVal = normalizeDefaultProfile(prefs.default_profile);
  const targetPid = profVal === "auto" ? "software_engineering" : profVal;
  const profObj = profVal === "none" ? null : domainProfiles.find((p) => p.id === targetPid) || null;
  const ov = normalizeProfileModelOverrides(prefs.profile_model_overrides)[targetPid];
  const wf = resolveEffectiveTwoStage(profObj, ov);
  const effSummary = resolveEffectiveStageSummary(prefs, wf, quota);
  const agyRec = parseAgyRecommendation(wf.design.agy_model);
  const profPill =
    profVal === "auto"
      ? t("twoStageAutoMatchPill")
      : profVal === "none"
        ? t("sbProfileNoneShort")
        : profileShortLabel(profVal, profObj);
  const engineChip = renderEngineBadge(engId, engines);
  const stageChip = independent
    ? t("engAuthIndependentBadge")
    : `${effSummary.model.replace(/^gpt-/i, "")} ${effSummary.design}/${effSummary.develop}/${effSummary.verify}${effSummary.isManual ? " (manual)" : effSummary.isElasticTrimmed ? " ⚡" : ""}`;
  return `<div class="sb-ready-card">
    <div class="sb-ready-pipeline">
      <div class="sb-ready-meta">
        ${engineChip}
        <span class="pill intel-pill-violet">${escapeHtml(profPill)}</span>
        <span class="pill ${independent ? "pill-ok" : "intel-pill-accent mono"}">${escapeHtml(stageChip)}</span>
        <span class="pill pill-ok mono">AGY · ${escapeHtml(agyRec.hasExplicitEffort ? `${agyRec.model} (${agyRec.effort})` : agyRec.raw)}</span>
      </div>
    </div>
  </div>`;
}

export function formatSessionContextText(opts: {
  key: string;
  prefs: UserPrefsPayload;
  domainProfiles?: DomainProfilePayload[];
  engines?: EngineSummaryPayload[] | null;
  includeDisableAck?: boolean;
  agyExhausted?: boolean;
  guardLine?: string;
  agyLine?: string;
  decisionLines?: string[];
  openStatusToolName?: string;
}): string {
  const {
    key,
    prefs,
    domainProfiles = [],
    engines = null,
    includeDisableAck = false,
    agyExhausted = false,
    guardLine = "",
    agyLine = "",
    decisionLines = [],
    openStatusToolName = "agy-codex-open-status",
  } = opts;
  const isTempKey = key.startsWith("conv-");
  const engine = normalizeExecutionEngine(prefs.execution_engine);
  const engineLabel = engineDisplayLabel(engine, engines);
  const resolvedProf = normalizeDefaultProfile(prefs.default_profile);
  const activePid = resolvedProf === "auto" ? "software_engineering" : resolvedProf;
  const activeProfObj = resolvedProf === "none" ? null : domainProfiles.find((prof) => prof.id === activePid) || null;
  const profileLabel =
    resolvedProf === "auto"
      ? t("twoStageAutoMatchPill")
      : resolvedProf === "none"
        ? t("sbProfileNoneShort")
        : profileShortLabel(resolvedProf, activeProfObj);
  const intensityLabel = intensityDisplayLabel(normalizeCollaborationIntensity(prefs.collaboration_intensity));
  const autonomyLabel = autonomyDisplayLabel(normalizeAutonomyLevel(prefs.default_autonomy));
  const elastic = normalizeQuotaElasticity(prefs.quota_elasticity);
  const elasticityLabel = !elastic.enabled
    ? t("ctxElasticOff")
    : elastic.mode === "conservative"
      ? t("sbElasticityConservative")
      : elastic.mode === "aggressive"
        ? t("sbElasticityAggressive")
        : t("sbElasticityBalanced");
  const exhaustedLabel = exhaustedDisplayLabel(normalizeExhaustedBehavior(prefs.quota_exhausted_behavior));

  const usesCodexPool = isAnyStageCodexPool(prefs, engines);
  const isIndependent = !usesCodexPool;
  const stageBindings = normalizeStageBindings(prefs.stage_bindings);
  const hasStageBindings = Object.keys(stageBindings).length > 0;
  const selectedEngineObj = engines?.find((e) => e.id === engine) || null;
  const effectiveExhaustedLabel = isIndependent ? t("engAuthIndependentBadge") : exhaustedLabel;
  const filteredDecisionLines = isIndependent
    ? decisionLines.filter((l) => !/source=codex\b/i.test(l))
    : decisionLines;
  const extraAlerts = [
    isIndependent ? "" : guardLine.trim(),
    agyLine.trim(),
    ...filteredDecisionLines.map((l) => l.trim()),
  ].filter(Boolean);

  const stageSummaryLine = (() => {
    if (!hasStageBindings) return "";
    const fmt = (stg: StageKey): string => {
      const b = stageBindings[stg];
      const eid = b?.engine_id || engine;
      const eObj = engines?.find((e) => e.id === eid) || null;
      const eLabel = engineDisplayLabel(eid, engines);
      const mLabel = b?.model || (isIndependentEngine(eid, engines) ? eObj?.default_model || t("engModelCliDefault") : "");
      const effLabel = b?.reasoning_effort || "";
      return `${stg}=${eLabel}${mLabel ? `/${mLabel}` : ""}${effLabel ? `(${effLabel})` : ""}`;
    };
    return `Stage Routing: ${fmt("plan")} | ${fmt("execute")} | ${fmt("review")}`;
  })();

  if (!prefs.codex_enabled && (prefs.has_session_override || includeDisableAck)) {
    const lines = [
      t("ctxStatusLine", { status: t("ctxStatusOff"), scope: t("ctxScopeSession") }),
      agyExhausted ? t("ctxDisabledAgyExhausted") : t("ctxDisabledLocal"),
    ];
    if (includeDisableAck && !isTempKey) {
      lines.push(t("ctxDisableAckLine", { tool: openStatusToolName, key }));
    }
    if (isTempKey) {
      lines.push(t("ctxTempKeyLine", { tool: openStatusToolName, key }));
    }
    if (extraAlerts.length) lines.push(...extraAlerts);
    lines.push(`[Codex Session Config | session_key=${key} | codex_enabled=false]`);
    return lines.join("\n");
  }

  if (!prefs.has_session_override) {
    const enabled = Boolean(prefs.codex_enabled);
    const lines = [
      t("ctxStatusLine", { status: enabled ? t("ctxStatusOn") : t("ctxStatusOff"), scope: t("ctxScopeGlobal") }),
      t("ctxEngineProfileLine", { engine: engineLabel, profile: profileLabel }),
      t("ctxPolicyLine", {
        intensity: intensityLabel,
        autonomy: autonomyLabel,
        elasticity: isIndependent ? t("ctxElasticOff") : elasticityLabel,
        exhausted: effectiveExhaustedLabel,
      }),
    ];
    if (isTempKey) {
      lines.push(t("ctxTempKeyLine", { tool: openStatusToolName, key }));
    }
    if (extraAlerts.length) lines.push(...extraAlerts);
    lines.push(`[Codex Session Config | session_key=${key} | codex_enabled=${enabled ? "true" : "false"} | scope=global]`);
    return lines.join("\n");
  }

  const activeOv = normalizeProfileModelOverrides(prefs.profile_model_overrides)[activePid];
  const activeWf = resolveEffectiveTwoStage(activeProfObj, activeOv);
  const lines = [
    t("ctxStatusLine", { status: t("ctxStatusOn"), scope: t("ctxScopeSession") }),
    t("ctxEngineProfileLine", { engine: engineLabel, profile: profileLabel }),
    t("ctxPolicyLine", {
      intensity: intensityLabel,
      autonomy: autonomyLabel,
      elasticity: elasticityLabel,
      exhausted: exhaustedLabel,
    }),
  ];
  if (hasStageBindings && stageSummaryLine) {
    lines.push(stageSummaryLine);
    lines.push(t("ctxAgyRecLine", { model: activeWf.design.agy_model }));
  } else if (isIndependent) {
    lines.push(
      t("ctxExternalModelLine", {
        model: selectedEngineObj?.default_model || t("engModelCliDefault"),
      }),
    );
    lines.push(t("ctxAgyRecLine", { model: activeWf.design.agy_model }));
  } else if (prefs.mode === "manual") {
    lines.push(
      t("ctxManualModelLine", {
        model: prefs.manual_model || DEFAULT_CODEX_FALLBACK_MODEL,
        effort: prefs.manual_reasoning_effort || "medium",
      }),
    );
  } else {
    const dm = activeWf.design.codex_model;
    const cm = activeWf.delivery.codex_model;
    const vm = activeWf.delivery.review_codex_model;
    if (dm === cm && cm === vm) {
      lines.push(
        t("ctxStagesSameModelLine", {
          model: dm,
          design: activeWf.design.codex_effort,
          develop: activeWf.delivery.codex_effort,
          verify: activeWf.delivery.review_codex_effort,
        }),
      );
    } else {
      lines.push(
        t("ctxStagesDiffModelLine", {
          designModel: dm,
          design: activeWf.design.codex_effort,
          devModel: cm,
          develop: activeWf.delivery.codex_effort,
          verifyModel: vm,
          verify: activeWf.delivery.review_codex_effort,
        }),
      );
    }
    lines.push(t("ctxAgyRecLine", { model: activeWf.design.agy_model }));
  }
  if (prefs.orchestration_note) {
    lines.push(t("ctxNoteLine", { note: prefs.orchestration_note }));
  }
  if (isTempKey) {
    lines.push(t("ctxTempKeyLine", { tool: openStatusToolName, key }));
  }
  if (extraAlerts.length) lines.push(...extraAlerts);
  lines.push(`[Codex Session Config | session_key=${key} | codex_enabled=true]`);
  return lines.join("\n");
}
