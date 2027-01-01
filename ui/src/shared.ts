import {
  applyDocumentTheme,
  applyHostStyleVariables,
  type App,
} from "@modelcontextprotocol/ext-apps";
import { unknown as unknownResult } from "zod/v4-mini";
import { getLang, t } from "./i18n.js";
import { ICONS } from "./icons.js";
import type { OrbState } from "./particle-orb.js";
import { normalizeWarmupDraft, renderCodexWarmupCard } from "./warmup-ui.js";
export { collectWarmupDraftFromDom, nextSuggestedWarmupSlot, normalizeWarmupDraft } from "./warmup-ui.js";
import { installFloatingTooltips, POPOVER_UI_CSS } from "./popover-ui.js";
export * from "./popover-ui.js";

export const APP_VERSION = "2.11.1";
export const DEFAULT_REASONING_EFFORTS = [
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
  "ultra",
  "persistent",
] as const;

type HostContext = ReturnType<App["getHostContext"]>;

const lastElementHtml = new WeakMap<HTMLElement, string>();

export function setElementHtmlIfChanged(el: HTMLElement | null, nextHtml: string): boolean {
  if (!el) return false;
  if (lastElementHtml.get(el) === nextHtml) return false;
  el.innerHTML = nextHtml;
  lastElementHtml.set(el, nextHtml);
  return true;
}

export const CODEX_MARK_SVG = ICONS.codexMark;
export const SHIELD_SVG = ICONS.shield;

export interface TokenUsage {
  input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  reasoning_output_tokens: number;
  total_tokens: number;
}

export interface ChangedFile {
  path: string;
  status: string;
}

export interface CallStep {
  ts: string;
  kind: string;
  label: string;
  item_id?: string | null;
  action?: string;
  status?: "in_progress" | "completed" | "failed" | "declined" | string;
  target?: string | null;
  tool_name?: string | null;
  detail?: string | null;
  duration_ms?: number | null;
  exit_code?: number | null;
  files_count?: number | null;
  lines_added?: number | null;
  lines_removed?: number | null;
}

export interface PlanStep {
  step: string;
  status: "pending" | "in_progress" | "completed";
}

export interface ActivityStats {
  total_actions: number;
  completed_actions: number;
  failed_actions: number;
  reads: number;
  searches: number;
  commands: number;
  edits: number;
  files_touched: number;
  mcp_tools: number;
  web_searches: number;
  reasoning: number;
}

export interface TelemetryDay {
  date: string;
  label: string;
  calls: number;
  tokens: number;
  failed: number;
}

export interface CodexCallPayload {
  tool?: string;
  engine?: ExecutionEngine | null;
  status?: string;
  job_id?: string;
  thread_id?: string;
  turn_id?: string;
  model?: string;
  reasoning_effort?: string;
  sandbox?: string;
  cwd?: string;
  duration_ms?: number;
  elapsed_ms?: number;
  token_usage?: TokenUsage | null;
  text?: string;
  summary_preview?: string;
  prompt_preview?: string;
  progress_note?: string;
  progress_revision?: number;
  steps?: CallStep[];
  step_count?: number;
  plan?: PlanStep[];
  plan_explanation?: string | null;
  plan_done?: number;
  plan_total?: number;
  plan_truncated?: boolean;
  current_stage?: string | null;
  stages_seen?: string[];
  activity_stats?: ActivityStats | null;
  token_usage_scope?: "turn" | "last" | "thread" | null;
  changed_files?: ChangedFile[];
  changed_files_total?: number;
  diff_stat?: string;
  error?: string;
  result?: CodexCallPayload | null;
}

export interface TelemetryModelBucket {
  model: string;
  calls: number;
  completed: number;
  failed: number;
  total_tokens: number;
  total_duration_ms: number;
  avg_duration_ms: number;
  efforts: Record<string, number>;
}

export interface RouteSwitchPayload {
  active_account_id?: string | null;
  from_account_id?: string | null;
  to_account_id?: string | null;
  switched?: boolean;
  failover_count?: number;
  account_trail?: string[];
  reason?: string | null;
  at?: number | null;
}

export interface ResetCreditHistoryEntry {
  account_id: string;
  account_label: string;
  credit_id?: string | null;
  outcome: string;
  trigger: string;
  at: number;
}

export interface TelemetryRecord {
  call_id: string;
  job_id?: string | null;
  timestamp: string;
  date: string;
  tool: string;
  engine?: ExecutionEngine | null;
  account_id?: string | null;
  binding_mode?: "pinned" | "follow_global" | string | null;
  status: string;
  model: string;
  reasoning_effort: string;
  sandbox: string;
  cwd: string;
  thread_id?: string | null;
  session_key?: string | null;
  duration_ms: number;
  elapsed_ms?: number;
  token_usage?: TokenUsage | null;
  prompt_preview: string;
  summary_preview: string;
  progress_note?: string;
  progress_revision?: number;
  steps?: CallStep[];
  step_count?: number;
  plan?: PlanStep[];
  plan_explanation?: string | null;
  plan_done?: number;
  plan_total?: number;
  plan_truncated?: boolean;
  current_stage?: string | null;
  stages_seen?: string[];
  activity_stats?: ActivityStats | null;
  token_usage_scope?: "turn" | "last" | "thread" | null;
  changed_files?: ChangedFile[];
  changed_files_total?: number;
  diff_stat?: string;
  execution_track?: "direct" | "dual_plan" | "wave" | "escalated" | null;
  track_reasons?: string[];
  profile_id?: string | null;
  collaboration_pattern?: string | null;
  autonomy_level?: string | null;
  wave_id?: string | null;
  review_verdict?: "pass" | "fail" | string | null;
  blocker_count?: number | null;
  blocker_categories?: string[];
  review_round?: number | null;
  cross_model_verified?: boolean | null;
  started_at?: string | null;
  ended_at?: string | null;
  error?: string | null;
  wrapup_summary?: string | null;
  wrapup_owner?: "antigravity" | "codex" | string | null;
  resets_at?: number | null;
  resets_at_iso?: string | null;
  routing?: RouteSwitchPayload | null;
}

export interface SidebarSessionItem {
  session_key: string;
  title?: string | null;
  has_active?: boolean;
  last_call_at?: string | null;
}

export interface QualitySummaryPayload {
  total_reviews: number;
  round1_reviews: number;
  round1_passes: number;
  first_pass_rate: number | null;
  total_blockers: number;
  avg_blockers_per_review: number;
  cross_model_reviews: number;
  cross_model_rate: number | null;
  wave_calls: number;
  top_blocker_categories: { category: string; count: number }[];
}

export interface ProfileStatsBucket {
  profile_id: string;
  calls: number;
  completed: number;
  failed: number;
  reviews: number;
  round1_reviews: number;
  round1_passes: number;
  first_pass_rate: number | null;
  total_blockers: number;
  total_tokens: number;
}

export interface WaveSnapshotPayload {
  wave_id: string;
  status: string;
  profile_id?: string | null;
  current_layer: number;
  layer_count: number;
  elapsed_ms: number;
  aggregated: {
    completed_count: number;
    failed_count: number;
    skipped_count: number;
    cancelled_count: number;
    total_count: number;
  };
}

export type GlobalRuleTargetStatus =
  | "managed_current"
  | "managed_outdated"
  | "manual_present"
  | "missing"
  | "conflict"
  | "skipped"
  | "error";

export type GlobalRulesSummaryStatus =
  | "applied"
  | "manual"
  | "outdated"
  | "partial"
  | "missing"
  | "conflict"
  | "error";

export interface GlobalRuleTargetPayload {
  path: string;
  codex_home: string;
  is_default_home: boolean;
  account_ids: string[];
  account_labels: string[];
  has_disabled_only?: boolean;
  exists: boolean;
  before_status?: GlobalRuleTargetStatus;
  status: GlobalRuleTargetStatus;
  changed: boolean;
  size_bytes: number;
  over_budget: boolean;
  managed_version: string | null;
  manual_equivalent: boolean;
  override_file_present: boolean;
  warnings: string[];
  error: string | null;
}

export interface PiAgentAuthState {
  agent_dir: string;
  auth_path: string;
  pi_auth_synced: boolean;
  codex_auth_available: boolean;
  auth_ready: boolean;
  auth_source: "codex_bridge" | "missing" | string;
  provider: string;
  email: string | null;
  account_id: string;
  expires_at_ms?: number | null;
}

export interface PiAgentStepResult {
  id: string;
  status: "ok" | "skipped" | "warning" | "failed" | string;
  detail: string;
}

export interface CodexRuntimeStatusPayload {
  installed: boolean;
  codex_exe: string | null;
  version: string | null;
  auth_ready: boolean;
  auth_mode: "chatgpt_official" | "api_key" | "missing" | string;
  email: string | null;
  plan_type: string | null;
  account_id: string;
  codex_home: string;
  ready: boolean;
  error: string | null;
  source?: "existing" | "managed" | "none" | string;
  can_setup?: boolean;
  can_remove_managed?: boolean;
  install_command?: string;
  npm_available?: boolean;
}

export interface EngineCapabilitiesPayload {
  streaming: boolean;
  resume: boolean;
  tools: boolean;
  read_only: boolean;
  workspace_write: boolean;
  model_selection: boolean;
  reasoning_effort: boolean;
  image_generation?: boolean;
}

export interface CustomEngineConfigPayload {
  id?: string;
  name: string;
  description?: string;
  enabled?: boolean;
  executable: string;
  args?: string[];
  readonly_args?: string[];
  write_args?: string[];
  prompt_transport?: "stdin" | "arg";
  prompt_arg_template?: string;
  output_format?: "text" | "json" | "jsonl";
  model_flag?: string;
  default_model?: string;
  models?: string[];
  models_args?: string[];
  effort_flag?: string;
  resume_flag?: string;
  version_args?: string[];
  env_names?: string[];
  timeout_sec?: number;
  supports_readonly?: boolean;
  supports_workspace_write?: boolean;
}

export interface CustomProviderInfoPayload {
  id: string;
  name?: string;
  base_url?: string;
  wire_api?: string;
  env_key?: string;
}

export interface EngineSummaryPayload {
  id: string;
  name: string;
  name_zh?: string;
  description?: string;
  description_zh?: string;
  builtin: boolean;
  kind: "codex" | "pi" | "claude-code" | "gemini-cli" | "opencode" | "custom" | string;
  account_policy: "codex_pool" | "independent";
  enabled: boolean;
  installed: boolean;
  ready: boolean;
  version: string | null;
  executable: string | null;
  resolved_command?: string[] | null;
  auth_hint?: string | null;
  auth_hint_zh?: string | null;
  default_model?: string | null;
  models?: string[];
  pool_models?: string[];
  custom_models?: string[];
  custom_providers?: CustomProviderInfoPayload[];
  discovered_models?: string[];
  configured_models?: string[];
  preset_models?: string[];
  candidate_models?: string[];
  model_selection_mode?: "auto" | "selected";
  selected_models?: string[];
  supported_efforts?: string[];
  supports_model_discovery?: boolean;
  capabilities: EngineCapabilitiesPayload;
  warnings: string[];
  error?: string | null;
  revision?: number;
  custom_config?: CustomEngineConfigPayload | null;
}

export interface EngineTestResultPayload {
  ok: boolean;
  action: "engine_test" | "engine_probe" | string;
  engine_id: string;
  mode?: "probe" | "smoke_prompt" | string;
  duration_ms?: number;
  version?: string | null;
  executable?: string | null;
  output_preview?: string | null;
  tested_model?: string | null;
  confirmed_model?: string | null;
  error?: string | null;
  engine?: EngineSummaryPayload;
}

export interface EngineImportPreviewPayload {
  to_create: string[];
  to_overwrite: string[];
  to_skip: string[];
  builtin_overrides: string[];
  warnings?: string[];
}

export interface PiAgentStatusPayload {
  ok: boolean;
  action: "status" | "setup" | "sync_auth" | "remove_managed" | string;
  package_name: string;
  pinned_version: string;
  min_node_version: string;
  execution_engine: ExecutionEngine;
  installed: boolean;
  source: "managed" | "global" | "env" | "none" | string;
  version: string | null;
  cli_js: string | null;
  exe_path: string | null;
  runtime_dir: string;
  node_exe: string | null;
  node_version: string | null;
  node_ok: boolean;
  npm_exe: string | null;
  git_bash: string | null;
  git_bash_ok: boolean;
  auth: PiAgentAuthState;
  ready: boolean;
  can_setup: boolean;
  can_remove_managed: boolean;
  warnings: string[];
  codex_runtime?: CodexRuntimeStatusPayload;
  engines?: EngineSummaryPayload[];
  active_engine?: string;
  engines_revision?: number;
}

export interface PiAgentActionPayload {
  ok: boolean;
  action:
    | "status"
    | "setup"
    | "sync_auth"
    | "remove_managed"
    | "setup_codex"
    | "remove_managed_codex"
    | "engine_list"
    | "engine_probe"
    | "engine_save"
    | "engine_delete"
    | "engine_test"
    | "engine_select"
    | "engine_reset"
    | "engine_models"
    | "engine_import"
    | "engine_export"
    | string;
  steps?: PiAgentStepResult[];
  auth_synced?: boolean;
  switched_to_pi?: boolean;
  switched_to_codex?: boolean;
  synced?: boolean;
  removed?: boolean;
  email?: string | null;
  error?: string | null;
  message?: string;
  status?: PiAgentStatusPayload;
  codex_runtime?: CodexRuntimeStatusPayload;
  engine?: EngineSummaryPayload;
  engines?: EngineSummaryPayload[];
  active_engine?: string;
  revision?: number;
  engines_revision?: number;
  deleted_id?: string;
  engine_id?: string;
  mode?: "probe" | "smoke_prompt" | string;
  duration_ms?: number;
  version?: string | null;
  executable?: string | null;
  output_preview?: string | null;
  tested_model?: string | null;
  confirmed_model?: string | null;
  models?: string[];
  discovered_models?: string[];
  configured_models?: string[];
  preset_models?: string[];
  candidate_models?: string[];
  model_selection_mode?: "auto" | "selected";
  selected_models?: string[];
  default_model?: string | null;
  supported_efforts?: string[];
  bundle?: Record<string, unknown>;
  dry_run?: boolean;
  preview?: EngineImportPreviewPayload;
  created?: string[];
  overwritten?: string[];
  skipped?: string[];
  updated_builtins?: string[];
}

export interface GlobalRulesPayload {
  ok: boolean;
  action: "status" | "apply" | "adopt_manual" | "remove";
  scope: "all" | "active";
  outcome: "ok" | "unchanged" | "partial" | "failed";
  rule_id: string;
  rule_version: string;
  rule_title_zh: string;
  rule_title_en: string;
  rule_points_zh: string[];
  rule_points_en: string[];
  rule_markdown: string;
  budget_bytes: number;
  summary_status: GlobalRulesSummaryStatus;
  counts: {
    total: number;
    managed_current: number;
    managed_outdated: number;
    manual_present: number;
    missing: number;
    conflict: number;
    skipped: number;
    error: number;
    changed: number;
  };
  can_apply: boolean;
  can_adopt_manual: boolean;
  can_remove: boolean;
  targets: GlobalRuleTargetPayload[];
  message: string;
}

export const DEFAULT_CODEX_FALLBACK_MODEL = "gpt-6.3-astra";

export const AGY_RECOMMENDED_MODELS = [
  "Gemini Neon (XHigh)",
  "Gemini Neon (High)",
  "Gemini Neon (Medium)",
  "Gemini Neon (Low)",
  "Gemini Helium (High)",
  "Gemini Helium (Medium)",
  "Gemini Helium (Low)",
  "Gemini Carbon (High)",
  "Orchestrator (Neon)",
  "Claude Opus 5.5",
] as const;

export interface TwoStageWorkflowPayload {
  design: {
    title_zh: string;
    title_en: string;
    draft_task_zh: string;
    draft_task_en: string;
    agy_model: string;
    audit_task_zh: string;
    audit_task_en: string;
    codex_model: string;
    codex_effort: string;
  };
  delivery: {
    title_zh: string;
    title_en: string;
    develop_title_zh?: string;
    develop_title_en?: string;
    verify_title_zh?: string;
    verify_title_en?: string;
    execute_task_zh: string;
    execute_task_en: string;
    execute_owner: "codex" | "antigravity" | "hybrid" | string;
    codex_model: string;
    codex_effort: string;
    review_task_zh: string;
    review_task_en: string;
    review_agy_model: string;
    review_codex_model: string;
    review_codex_effort: string;
    non_blocking_pass: boolean;
  };
  anti_bloat_directive?: string;
  review_gate_directive?: string;
}

export interface DomainProfilePayload {
  id: string;
  name: string;
  name_zh: string;
  description: string;
  description_zh: string;
  builtin?: boolean;
  source?: string;
  default_pattern: string;
  risk_floor?: string;
  verification?: {
    mode: string;
    reviewer_role: string;
    blocker_rubric?: string[];
  };
  two_stage_workflow?: TwoStageWorkflowPayload;
}

export interface TelemetrySnapshot {
  revision?: string;
  unchanged?: boolean;
  active_calls: TelemetryRecord[];
  active_waves?: WaveSnapshotPayload[];
  stats: {
    today_calls: number;
    total_calls: number;
    success_count: number;
    failed_count: number;
    avg_duration_ms: number;
    p95_duration_ms?: number;
    daily_7d?: TelemetryDay[];
    total_tokens: number;
    input_tokens: number;
    cached_input_tokens: number;
    output_tokens: number;
    reasoning_output_tokens: number;
    cache_hit_rate: number;
    by_model: TelemetryModelBucket[];
    by_profile?: ProfileStatsBucket[];
    quality_summary?: QualitySummaryPayload;
  };
  history: TelemetryRecord[];
  session_titles?: Record<string, string>;
  resolved_session_key?: string | null;
  binding_mode?: "explicit" | "auto_restored" | "unbound" | string;
  session_title?: string | null;
  recent_sessions?: SidebarSessionItem[];
  last_activation?: {
    seq: number;
    session_key: string;
    codex_enabled: boolean;
    at: number;
  } | null;
  last_sync?: {
    seq: number;
    session_key: string;
    at: number;
  } | null;
  last_view?: {
    session_key: string;
    viewed_at_ms: number;
    mtime_us: number;
  } | null;
  last_invocation?: {
    seq: number;
    session_key: string;
    started_at_ms: number;
  } | null;
  quota?: QuotaPayload | null;
  defaults: {
    default_model?: string | null;
    default_reasoning_effort?: string | null;
    codex_exe?: string | null;
  };
}

export interface ModelListPayload {
  configured_default_model?: string | null;
  models: {
    id: string;
    display_name: string;
    description: string;
    default_reasoning_effort?: string | null;
    supported_reasoning_efforts: string[];
    is_cli_default: boolean;
    is_configured_default: boolean;
  }[];
}

export interface ThreadListPayload {
  action: "list";
  count: number;
  auto_pruned_deleted?: number;
  archived_count?: number;
  threads: {
    thread_id: string;
    engine?: ExecutionEngine | null;
    account_id?: string | null;
    model?: string | null;
    reasoning_effort?: string | null;
    cwd: string;
    turn_count: number;
    session_key?: string | null;
    session_title?: string | null;
    conversation_state?: "active" | "archived" | "unknown";
  }[];
}

export interface QuotaWindow {
  used_percent: number;
  remaining_percent: number;
  window_minutes: number;
  resets_at?: number | null;
}

export interface ResetCreditItem {
  id: string;
  status: string;
  reset_type: string;
  granted_at?: number | null;
  expires_at?: number | null;
  title?: string | null;
  description?: string | null;
}

export interface QuotaGuardDispositionPayload {
  source?: "codex" | "agy" | string;
  policy?: "auto_handback" | "ask_user" | string;
  action_required?: "handback_local" | "ask_user_choice" | "wait_rotation" | "retry_on_rotated_account" | "switch_secondary_pool" | string;
  rotation_state?: "none" | "waiting_cooldown" | "ready_to_rotate" | "rotated" | string;
  agy_availability?: "usable" | "exhausted" | "unknown" | string;
  solo_antigravity_mode?: boolean;
  available_choices?: string[];
  recommended_choice?: string | null;
  resets_at?: number | null;
  resets_at_iso?: string | null;
  resume_wait_sec?: number | null;
  reset_is_standby?: boolean;
  reset_account_id?: string | null;
  reset_account_label?: string | null;
  active_resets_at?: number | null;
  active_resets_at_iso?: string | null;
}

export interface QuotaGuardPayload {
  active: boolean;
  paused: boolean;
  strategy_tier: "disabled" | "api_key" | "unknown" | "normal" | "paused_antigravity_only" | string;
  threshold_percent: number;
  primary_remaining_percent?: number | null;
  primary_used_percent?: number | null;
  resets_at?: number | null;
  resets_at_iso?: string | null;
  reset_estimated?: boolean;
  seconds_until_reset?: number | null;
  reset_is_standby?: boolean;
  reset_account_id?: string | null;
  reset_account_label?: string | null;
  active_resets_at?: number | null;
  active_resets_at_iso?: string | null;
  triggered_at?: number | null;
  auto_resumed?: boolean;
  reason?: string | null;
  message?: string | null;
  active_account_id?: string | null;
  active_account_label?: string | null;
  can_rotate?: boolean;
  cooldown_active?: boolean;
  next_available_account?: string | null;
  in_flight_turns?: number;
  binding_mode?: "pinned" | "follow_global" | string | null;
  disposition?: QuotaGuardDispositionPayload | null;
}

export interface CodexAccountEntry {
  id: string;
  label: string;
  name?: string | null;
  email?: string | null;
  account_fingerprint?: string | null;
  codex_home: string;
  enabled: boolean;
  auto_switch_enabled?: boolean;
  priority?: number;
  is_active: boolean;
  has_auth: boolean;
  plan_type?: string | null;
  primary_remaining_percent?: number | null;
  primary_used_percent?: number | null;
  secondary_remaining_percent?: number | null;
  secondary_used_percent?: number | null;
  secondary_resets_at?: number | null;
  secondary_resets_at_iso?: string | null;
  projected_weekly_resets_at?: number | null;
  reset_credits_available?: number | null;
  reset_credits?: ResetCreditItem[];
  reset_eligible_hint?: boolean | null;
  credits_checked_at?: number | null;
  credits_status?: "fresh" | "cached" | "unknown" | "unavailable" | string;
  primary_estimated_reset?: boolean;
  secondary_estimated_reset?: boolean;
  effective_primary_remaining?: number | null;
  effective_secondary_remaining?: number | null;
  weekly_exhausted?: boolean;
  paused: boolean;
  resets_at?: number | null;
  resets_at_iso?: string | null;
  seconds_until_reset?: number | null;
  reason?: string | null;
  last_checked_at?: number | null;
  in_flight_turns?: number;
  pinned_session_count?: number;
  switch_group?:
    | "active"
    | "ready"
    | "assumed_reset"
    | "low_weekly_warning"
    | "tail_fallback"
    | "five_hour_limited"
    | "weekly_exhausted"
    | "manual_only"
    | "unavailable"
    | string;
  switch_rank?: number;
}

export interface CodexAccountBinding {
  mode: "pinned" | "follow_global";
  pinned_account_id?: string | null;
  effective_account_id?: string | null;
  effective_account_label?: string | null;
  global_active_account_id?: string | null;
  global_active_account_label?: string | null;
  status: "ready" | "disabled" | "missing" | "no_auth" | string;
}

export interface PendingBrowserLoginPayload {
  active: boolean;
  status: "idle" | "waiting" | "completed" | "failed" | "cancelled" | string;
  auth_url?: string | null;
  started_at?: number | null;
  completed_account_id?: string | null;
  completed_account_label?: string | null;
  updated_existing?: boolean;
  error?: string | null;
}

export interface CodexAutoSwitchCandidate {
  account_id: string;
  label: string;
  email?: string | null;
  weekly_resets_at?: number | null;
  five_hour_resets_at?: number | null;
  tier?: "normal" | "tail" | string;
  weekly_remaining_percent?: number | null;
  selection_reason:
    | "earliest_weekly_reset"
    | "earliest_five_hour_reset"
    | "highest_weekly_balance"
    | "highest_five_hour_balance"
    | "priority"
    | "only_candidate"
    | string;
}

export interface CodexAutoSwitchLastEvent {
  trigger: "quota_blocked" | "proactive_earliest_reset" | string;
  at: number;
  target_account_id?: string | null;
  target_label?: string | null;
  target_email?: string | null;
  outcome: "switched" | "blocked" | "failed" | string;
  reason_code?: string | null;
}

export interface CodexAutoSwitchFallbackCandidate extends CodexAutoSwitchCandidate {
  weekly_remaining_percent?: number | null;
}

export interface CodexAutoSwitchUpcomingReset {
  account_id?: string;
  id?: string;
  label?: string;
  email?: string | null;
  weekly_resets_at: number;
}

export interface CodexAutoSwitchState {
  enabled: boolean;
  proactive_earliest_reset: boolean;
  low_quota_threshold_percent?: number | null;
  effective_low_quota_threshold_percent?: number | null;
  status: "disabled" | "watching" | "blocked_no_candidates" | "cooldown" | "waiting_idle" | string;
  reason_code?: string | null;
  cooldown_until?: number | null;
  next_candidate?: CodexAutoSwitchCandidate | null;
  fallback_candidate?: CodexAutoSwitchFallbackCandidate | null;
  upcoming_reset?: CodexAutoSwitchUpcomingReset | null;
  last_event?: CodexAutoSwitchLastEvent | null;
}

export interface DailyWarmupConfig {
  enabled: boolean;
  times: string[];
  account_scope: "all" | "selected" | "active_only";
  account_ids: string[];
  relay_enabled?: boolean;
  relay_threshold_percent?: number;
}

export interface WarmupRelayEntry {
  relay_key?: string;
  active_account_id?: string;
  active_5h_resets_at?: number | null;
  active_5h_remaining_percent?: number | null;
  target_account_id: string;
  target_label?: string;
  status: "ok" | "skipped_active_5h" | "skipped_weekly_exhausted" | "probe_failed" | "rate_limited" | "error" | "in_progress" | string;
  resets_at?: number | null;
  ran_at?: number | null;
  updated_at?: number | null;
  error?: string | null;
}

export interface WarmupRunEntry {
  account_id: string;
  label?: string;
  slot: string;
  date?: string;
  status: "ok" | "rate_limited" | "error" | "skipped" | "already_ran" | "in_progress" | string;
  model?: string | null;
  duration_ms?: number;
  quota_refreshed?: boolean;
  ran_at?: number | null;
  manual?: boolean;
  error?: string | null;
}

export interface ExternalScheduleTask {
  id: string;
  name: string;
  source: "antigravity_automation" | "codex_automation" | "windows_task" | string;
  enabled: boolean | null;
  running?: boolean;
  schedule_label: string;
  covers_daily: boolean;
  account_id?: string;
  account_label?: string;
}

export interface ExternalSchedulesSummary {
  checked_at?: number | null;
  source?: string;
  total_count: number;
  active_count: number;
  daily_active_count: number;
  warmup_redundant: boolean;
  tasks: ExternalScheduleTask[];
}

export interface WarmupDeferredEntry {
  account_id: string;
  date?: string;
  source_slot: string;
  resets_at?: number | null;
  run_at: number;
  target_hhmm: string;
  status?: string;
}

export interface WarmupStatusPayload {
  config: DailyWarmupConfig;
  target_account_ids: string[];
  running: boolean;
  today?: string;
  next_slot?: string | null;
  os_sync?: {
    ok: boolean;
    mode: "windows_schtasks" | "in_process_only" | string;
    synced_at?: number | null;
    tasks?: string[];
    error?: string | null;
  } | null;
  last_by_account?: Record<string, WarmupRunEntry>;
  today_by_account?: Record<string, WarmupRunEntry[]>;
  deferred_by_account?: Record<string, WarmupDeferredEntry>;
  last_batch?: {
    ran_at: number;
    date?: string;
    slot: string;
    manual?: boolean;
    total: number;
    succeeded: number;
    failed: number;
    results?: WarmupRunEntry[];
  } | null;
  last_relay?: WarmupRelayEntry | null;
  external_schedules?: ExternalSchedulesSummary | null;
}

export interface AccountPoolPayload {
  rotation_enabled: boolean;
  routing_revision?: number;
  active_account_id: string;
  active_account_label: string;
  best_account_id?: string | null;
  best_account_label?: string | null;
  total_accounts: number;
  enabled_accounts: number;
  auto_switch_accounts?: number;
  healthy_accounts: number;
  in_flight_turns: number;
  total_in_flight_turns?: number;
  account_binding?: CodexAccountBinding | null;
  earliest_resets_at?: number | null;
  earliest_resets_at_iso?: string | null;
  earliest_reset_account_id?: string | null;
  pending_login?: PendingBrowserLoginPayload | null;
  manual_pin_until?: number | null;
  auto_switch?: CodexAutoSwitchState | null;
  warmup?: WarmupStatusPayload | null;
  reset_credit_history?: ResetCreditHistoryEntry[];
  accounts: CodexAccountEntry[];
}

export interface QuotaPayload {
  available: boolean;
  account_id?: string | null;
  rotated_to_account_id?: string | null;
  mode: "chatgpt_official" | "api_key" | "unavailable";
  ordinary_usage_allowed?: boolean;
  reset_eligible_hint?: boolean;
  plan_type?: string | null;
  primary?: QuotaWindow | null;
  secondary?: QuotaWindow | null;
  reset_credits_available?: number;
  reset_credits?: ResetCreditItem[];
  quota_guard?: QuotaGuardPayload | null;
  fetched_at?: number;
  next_auto_refresh_at?: number | null;
  reason?: string;
}

export type ResetCreditMetric =
  | "primary_remaining_percent"
  | "secondary_remaining_percent"
  | "hours_to_5h_reset"
  | "hours_to_weekly_reset"
  | "reset_credits_available"
  | "ordinary_usage_blocked";

export type ResetCreditOp = "lte" | "lt" | "gte" | "gt" | "eq";

export interface ResetCreditCondition {
  metric: ResetCreditMetric;
  op: ResetCreditOp;
  value: number;
  priority: number;
}

export interface ResetCreditScenario {
  id: string;
  name: string;
  enabled: boolean;
  priority: number;
  conditions: ResetCreditCondition[];
}

export interface ResetCreditPolicy {
  allow_model_auto_use: boolean;
  allow_background_auto_use?: boolean;
  min_5h_remaining_percent: number;
  min_weekly_remaining_percent: number;
  max_hours_to_weekly_reset: number;
  min_reset_credits_reserve: number;
  scenarios: ResetCreditScenario[];
}

export interface TiboResetPost {
  id: string;
  url: string;
  text: string;
  published_at?: number | null;
  published_iso?: string | null;
  kind?: string;
  scope?: string;
  evidence?: string[] | string;
  matched_keywords?: string[];
  is_recent?: boolean;
  dismissed?: boolean;
}

export interface TiboResetPlan {
  id: string;
  post_id: string;
  url: string;
  text: string;
  published_at?: number | null;
  published_iso?: string | null;
  scheduled_at: number | null;
  scheduled_iso?: string | null;
  time_precision: "exact" | "approximate" | "unknown" | string;
  scope: "weekly" | "global" | string;
  source_timezone?: string | null;
  time_phrase?: string | null;
  evidence?: string[] | string;
  dismissed: boolean;
}

export interface TiboCorroboratedAccount {
  account_id: string;
  account_label?: string | null;
  detected_at: number;
  detected_iso?: string | null;
  prev_observed_at?: number | null;
  prev_weekly_remaining_percent?: number | null;
  curr_weekly_remaining_percent?: number | null;
  hours_before_normal_reset?: number | null;
}

export interface TiboInferredReset {
  id: string;
  kind: "inferred_from_quota" | string;
  detection_basis?: "quota_refill" | "cycle_shift_only" | string;
  shifted_hours?: number | null;
  account_id: string;
  account_label: string;
  detected_at: number;
  detected_iso?: string | null;
  prev_observed_at?: number | null;
  window_start_at?: number | null;
  latest_detected_at?: number | null;
  account_count?: number;
  corroborated_accounts?: TiboCorroboratedAccount[];
  prev_weekly_remaining_percent: number;
  curr_weekly_remaining_percent: number;
  prev_weekly_resets_at?: number | null;
  curr_weekly_resets_at?: number | null;
  hours_before_normal_reset: number;
  dismissed: boolean;
}

export interface TiboResetTimelineItem {
  id: string;
  source: "official_post" | "inferred_quota" | string;
  reset_at: number;
  reset_iso?: string | null;
  window_start_at?: number | null;
  window_end_at?: number | null;
  time_precision?: "exact" | "approximate" | "detected_window" | string;
  is_estimated_deadline?: boolean;
  label?: string | null;
  url?: string | null;
  account_id?: string | null;
  account_label?: string | null;
  account_count?: number;
  accounts?: TiboCorroboratedAccount[];
  detection_basis?: "official_post" | "quota_refill" | "cycle_shift_only" | string;
  prev_weekly_remaining_percent?: number | null;
  curr_weekly_remaining_percent?: number | null;
  hours_before_normal_reset?: number | null;
  shifted_hours?: number | null;
  interval_hours_from_prev?: number | null;
}

export interface TiboStatusIncident {
  id: string;
  name: string;
  status: string;
  impact: "none" | "minor" | "major" | "critical" | string;
  created_at: number;
  created_iso?: string | null;
  resolved_at?: number | null;
  resolved_iso?: string | null;
  url: string;
}

export interface TiboAdvisoryFactor {
  kind: "active_plan" | "unconfirmed_plan" | "tease_signal" | "active_incident" | "recent_incident" | string;
  weight: "confirmed" | "high" | "medium" | "low" | string;
  title: string;
  url?: string | null;
  at?: number | null;
}

export interface TiboResetAdvisory {
  level: "confirmed" | "high" | "medium" | "low" | "none" | string;
  basis?: "multi_signal" | string;
  status_ok?: boolean;
  status_checked_at?: number | null;
  active_incident_count?: number;
  recent_incident_count?: number;
  latest_incident?: TiboStatusIncident | null;
  factors?: TiboAdvisoryFactor[];
}

export interface TiboMonitorPayload {
  enabled: boolean;
  handle: string;
  display_name: string;
  profile_url: string;
  ok: boolean;
  source?: string | null;
  checked_at?: number | null;
  next_check_at?: number | null;
  lookback_hours?: number;
  poll_interval_hours?: number;
  scanned_recent_count?: number;
  has_alert: boolean;
  has_recent_reset?: boolean;
  tibo_says?: "scheduled" | "inferred_reset" | "unconfirmed" | "teased" | "quiet" | "offline" | "disabled" | string;
  plan_status?: "scheduled" | "inferred_reset" | "unconfirmed" | "teased" | "quiet" | "offline" | "disabled" | string;
  active_plan?: TiboResetPlan | null;
  unconfirmed_plan?: TiboResetPlan | null;
  tease_signal?: TiboResetPost | null;
  inferred_reset?: TiboInferredReset | null;
  last_inferred_reset?: TiboInferredReset | null;
  last_official_reset?: (TiboResetPost & { reset_at?: number | null; reset_iso?: string | null; scheduled_at?: number | null; dismissed?: boolean }) | null;
  latest_reset_post?: TiboResetPost | null;
  recent_reset_posts?: TiboResetPost[];
  recent_resets?: TiboResetTimelineItem[];
  last_reset_at?: number | null;
  last_reset_iso?: string | null;
  last_reset_text?: string | null;
  last_reset_url?: string | null;
  last_reset_source?: "official_post" | "inferred_quota" | null;
  reset_advisory?: TiboResetAdvisory | null;
  avg_interval_days?: number | null;
  predicted_next_reset_at?: number | null;
  predicted_next_reset_iso?: string | null;
  prediction_basis?: string;
  prediction_overdue?: boolean;
  reset_explanation_zh?: string;
  reset_explanation_en?: string;
  error?: string | null;
}

export type CollaborationIntensity = "light" | "standard" | "strict";
export type AutonomyLevel = "autopilot" | "checkpoint" | "copilot";
export type ElasticityMode = "balanced" | "conservative" | "aggressive";

export type StageKey = "plan" | "execute" | "review";

export interface StageBindingEntry {
  engine_id?: string;
  model?: string;
  reasoning_effort?: string;
}

export type StageBindingsMap = Partial<Record<StageKey, StageBindingEntry>>;

export const STAGE_KEYS: readonly StageKey[] = ["plan", "execute", "review"] as const;

export function normalizeStageBindings(raw: unknown): StageBindingsMap {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const src = raw as Record<string, unknown>;
  const out: StageBindingsMap = {};
  for (const stage of STAGE_KEYS) {
    const val = src[stage];
    if (!val || typeof val !== "object" || Array.isArray(val)) continue;
    const obj = val as Record<string, unknown>;
    const entry: StageBindingEntry = {};
    if (typeof obj.engine_id === "string") {
      const eid = obj.engine_id.trim().toLowerCase();
      if (eid && /^[a-z0-9][a-z0-9_-]{0,47}$/.test(eid)) entry.engine_id = eid;
    }
    if (typeof obj.model === "string") {
      const m = obj.model.trim();
      if (m) entry.model = m.slice(0, 160);
    }
    if (typeof obj.reasoning_effort === "string") {
      const eff = obj.reasoning_effort.trim().toLowerCase();
      if (eff) entry.reasoning_effort = eff;
    }
    if (entry.engine_id || entry.model || entry.reasoning_effort) {
      out[stage] = entry;
    }
  }
  return out;
}

export function stageBindingsKey(raw: unknown): string {
  const norm = normalizeStageBindings(raw);
  return STAGE_KEYS.map((s) => {
    const e = norm[s];
    return e ? `${s}:${e.engine_id || ""}|${e.model || ""}|${e.reasoning_effort || ""}` : "";
  })
    .filter(Boolean)
    .join(";");
}

export interface SidebarEngineVisibility {
  mode: "all" | "selected";
  ids: string[];
}

export function normalizeSidebarEngineVisibility(raw: unknown): SidebarEngineVisibility {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return { mode: "all", ids: [] };
  }
  const obj = raw as Record<string, unknown>;
  const mode = obj.mode === "selected" ? "selected" : "all";
  const rawIds = Array.isArray(obj.ids) ? obj.ids : [];
  const seen = new Set<string>();
  const ids: string[] = [];
  for (const item of rawIds) {
    if (typeof item !== "string") continue;
    const clean = item.trim().toLowerCase();
    if (!clean || !/^[a-z0-9][a-z0-9_-]{0,47}$/.test(clean) || seen.has(clean)) continue;
    seen.add(clean);
    ids.push(clean);
    if (ids.length >= 64) break;
  }
  return { mode, ids };
}

const CUSTOM_PROVIDER_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const CODEX_POOL_PROVIDER_NAMES = new Set(["openai", "openai-codex"]);

export function isCustomProviderModel(rawModel?: string | null): boolean {
  if (typeof rawModel !== "string") return false;
  const cleaned = rawModel.trim();
  const slash = cleaned.indexOf("/");
  if (slash <= 0 || slash >= cleaned.length - 1) return false;
  const prov = cleaned.slice(0, slash).trim();
  const bare = cleaned.slice(slash + 1).trim();
  if (!prov || !bare || /\s/.test(bare) || !CUSTOM_PROVIDER_ID_RE.test(prov)) return false;
  return !CODEX_POOL_PROVIDER_NAMES.has(prov.toLowerCase());
}

export function isAnyStageCodexPool(
  prefs: Pick<UserPrefsPayload, "execution_engine" | "stage_bindings">,
  engines?: EngineSummaryPayload[] | null,
): boolean {
  const baseEngine = normalizeExecutionEngine(prefs.execution_engine);
  const bindings = normalizeStageBindings(prefs.stage_bindings);
  for (const stage of STAGE_KEYS) {
    const eid = bindings[stage]?.engine_id || baseEngine;
    if (isIndependentEngine(eid, engines)) continue;
    const boundModel = bindings[stage]?.model;
    if (boundModel && isCustomProviderModel(boundModel)) continue;
    return true;
  }
  return false;
}

export interface ProfileModelOverrideEntry {
  design_agy_model?: string;
  design_codex_model?: string;
  design_codex_effort?: string;
  execute_codex_model?: string;
  execute_codex_effort?: string;
  review_agy_model?: string;
  review_codex_model?: string;
  review_codex_effort?: string;
}

export type ProfileModelOverridesMap = Record<string, ProfileModelOverrideEntry>;

export interface QuotaElasticityConfig {
  enabled: boolean;
  mode: ElasticityMode;
}

export interface RoutingPolicyPayload {
  policy_version: string;
  schema_version?: number;
  simple_owner: string;
  collaboration_patterns?: string[];
  collaboration_intensities?: string[];
  autonomy_levels?: string[];
  agy_model_policy?: string;
  builtin_profiles?: string[];
  simple_gate?: {
    mode: string;
    max_files: number;
    max_changed_lines: number;
    single_goal: boolean;
    low_risk_only: boolean;
    allow_explicit_codex_direct: boolean;
  };
  wave_dag?: {
    min_subtasks_auto: number;
    max_subtasks: number;
    require_contract_lock: boolean;
    require_disjoint_write_scopes: boolean;
  };
  quota_elasticity?: {
    default_enabled: boolean;
    default_mode: ElasticityMode;
    supported_modes: ElasticityMode[];
  };
}

export type QuotaExhaustedBehavior = "auto_handback" | "wait_for_reset" | "ask_user";
export type HandbackWrapupOwner = "antigravity" | "codex";

export function normalizeCollaborationIntensity(raw: unknown): CollaborationIntensity {
  if (raw === "light" || raw === "agy_heavy") return "light";
  if (raw === "strict" || raw === "codex_heavy") return "strict";
  return "standard";
}

export function normalizeProfileModelOverrides(raw: unknown): ProfileModelOverridesMap {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const out: ProfileModelOverridesMap = {};
  for (const [pid, entry] of Object.entries(raw as Record<string, unknown>)) {
    if (!/^[a-z0-9][a-z0-9_-]{1,47}$/.test(pid) || !entry || typeof entry !== "object" || Array.isArray(entry)) {
      continue;
    }
    const cleaned: ProfileModelOverrideEntry = {};
    const src = entry as Record<string, unknown>;
    const keys: (keyof ProfileModelOverrideEntry)[] = [
      "design_agy_model",
      "design_codex_model",
      "design_codex_effort",
      "execute_codex_model",
      "execute_codex_effort",
      "review_agy_model",
      "review_codex_model",
      "review_codex_effort",
    ];
    for (const k of keys) {
      if (typeof src[k] === "string" && (src[k] as string).trim()) {
        cleaned[k] = (src[k] as string).trim();
      }
    }
    if (Object.keys(cleaned).length > 0) {
      out[pid] = cleaned;
    }
  }
  return out;
}

export function normalizeAutonomyLevel(raw: unknown): AutonomyLevel {
  if (raw === "autopilot") return "autopilot";
  if (raw === "copilot") return "copilot";
  return "checkpoint";
}

export function normalizeDefaultProfile(raw: unknown): string {
  if (typeof raw === "string") {
    const trimmed = raw.trim();
    if (trimmed === "auto" || /^[a-z0-9][a-z0-9_-]{1,47}$/.test(trimmed)) {
      return trimmed;
    }
  }
  return "auto";
}

export function normalizeQuotaElasticity(raw: unknown): QuotaElasticityConfig {
  if (raw && typeof raw === "object") {
    const obj = raw as Record<string, unknown>;
    const mode: ElasticityMode =
      obj.mode === "conservative" ? "conservative" : obj.mode === "aggressive" ? "aggressive" : "balanced";
    return {
      enabled: obj.enabled === true,
      mode,
    };
  }
  return { enabled: false, mode: "balanced" };
}

export function normalizeExhaustedBehavior(raw: unknown): QuotaExhaustedBehavior {
  if (raw === "ask_user") return "ask_user";
  if (raw === "wait_for_reset") return "wait_for_reset";
  return "auto_handback";
}

export function normalizeWrapupOwner(raw: unknown): HandbackWrapupOwner {
  return raw === "codex" ? "codex" : "antigravity";
}

export function normalizeWrapupReservePct(raw: unknown): number {
  const num = Number(raw);
  if (!Number.isFinite(num)) return 3;
  return Math.max(0, Math.min(20, Math.round(num * 10) / 10));
}

export type ExecutionEngine = string;

const EXECUTION_ENGINE_ID_RE = /^[a-z0-9][a-z0-9_-]{0,47}$/;

export function normalizeExecutionEngine(raw: unknown): ExecutionEngine {
  if (typeof raw !== "string") return "codex";
  const cleaned = raw.trim().toLowerCase();
  return EXECUTION_ENGINE_ID_RE.test(cleaned) ? cleaned : "codex";
}

export function isIndependentEngine(
  engineId: string | null | undefined,
  engines?: EngineSummaryPayload[] | null,
): boolean {
  const norm = normalizeExecutionEngine(engineId);
  if (norm === "codex" || norm === "pi") return false;
  const matched = engines?.find((e) => e.id === norm);
  if (matched) return matched.account_policy === "independent";
  return true;
}

export function engineDisplayLabel(
  engineId: string | null | undefined,
  engines?: EngineSummaryPayload[] | null,
): string {
  const norm = normalizeExecutionEngine(engineId);
  const matched = engines?.find((e) => e.id === norm);
  if (matched) {
    return getLang() === "zh" ? matched.name_zh || matched.name : matched.name;
  }
  if (norm === "pi") return t("sbEnginePi");
  if (norm === "codex") return t("sbEngineCodex");
  if (norm === "claude-code") return "Claude Code";
  if (norm === "gemini-cli") return "Gemini CLI";
  if (norm === "opencode") return "OpenCode";
  return norm;
}

export function engineShortBadgeLabel(
  engineId: string | null | undefined,
  engines?: EngineSummaryPayload[] | null,
): string {
  const norm = normalizeExecutionEngine(engineId);
  if (norm === "codex") return "";
  if (norm === "pi") return "Pi";
  if (norm === "claude-code") return "Claude";
  if (norm === "gemini-cli") return "Gemini";
  if (norm === "opencode") return "OpenCode";
  const matched = engines?.find((e) => e.id === norm);
  if (matched) {
    const raw = getLang() === "zh" ? matched.name_zh || matched.name : matched.name;
    return raw.length > 14 ? `${raw.slice(0, 13)}…` : raw;
  }
  return norm.length > 14 ? `${norm.slice(0, 13)}…` : norm;
}

export interface UserPrefsPayload {
  codex_enabled: boolean;
  execution_engine?: ExecutionEngine;
  stage_bindings?: StageBindingsMap;
  sidebar_engine_visibility?: SidebarEngineVisibility;
  default_profile: string;
  collaboration_intensity: CollaborationIntensity;
  default_autonomy: AutonomyLevel;
  quota_elasticity: QuotaElasticityConfig;
  profile_model_overrides: ProfileModelOverridesMap;
  mode: "auto" | "manual";
  manual_model: string | null;
  manual_reasoning_effort: string | null;
  auto_primary_model: string;
  auto_review_model: string;
  auto_effort_by_stage: {
    plan: string;
    execute: string;
    review: string;
  };
  block_high_cost_models: boolean;
  auto_check_update?: boolean;
  dismissed_update_version?: string;
  slim_codex_runtime?: boolean;
  sidebar_default_view?: "all" | "session";
  quota_guard_5h_min_remaining_percent?: number;
  quota_exhausted_behavior?: QuotaExhaustedBehavior;
  handback_wrapup_owner?: HandbackWrapupOwner;
  codex_wrapup_reserve_percent?: number;
  global_codex_enabled?: boolean;
  global_quota_exhausted_behavior?: QuotaExhaustedBehavior;
  tibo_monitor_enabled?: boolean;
  account_rotation_enabled?: boolean;
  account_proactive_earliest_reset?: boolean;
  codex_accounts?: { id: string; label: string; codex_home?: string; enabled?: boolean }[];
  codex_account_id?: string | null;
  daily_warmup?: DailyWarmupConfig;
  orchestration_note: string;
  reset_credit_policy: ResetCreditPolicy;
  routing_policy?: RoutingPolicyPayload;
  primary_model?: string;
  effective_mode?: string;
  prefs_scope?: "session" | "global";
  session_key?: string | null;
  has_session_override?: boolean;
  has_policy_override?: boolean;
  session_override_keys?: string[];
  session_override_count?: number;
}

export interface ConsumeResetCreditPayload {
  ok: boolean;
  outcome: "reset" | "nothingToReset" | "noCredit" | "alreadyRedeemed" | string;
  idempotency_key?: string;
  account_id?: string | null;
  quota?: QuotaPayload | null;
  pool?: AccountPoolPayload | null;
}

export type QuotaDecisionAction =
  | "wait_for_reset"
  | "handback_local"
  | "manual_resume"
  | "offload_to_codex"
  | "switch_secondary_pool"
  | "cancel_task"
  | "dismiss";

export interface QuotaDecisionRecord {
  decision_id: string;
  dedupe_key: string;
  session_key: string | null;
  source: "codex" | "agy";
  state:
    | "pending"
    | "waiting_reset"
    | "resuming"
    | "ready_to_resume"
    | "resolved"
    | "cancelled"
    | "action_failed"
    | "superseded";
  revision: number;
  stage: string;
  reason: string;
  tool: string | null;
  job_id: string | null;
  thread_id: string | null;
  cwd: string | null;
  prompt_preview: string;
  resets_at: number | null;
  resets_at_iso: string | null;
  resume_wait_sec: number | null;
  available_choices: string[];
  recommended_choice: string | null;
  secondary_pool_usable: boolean;
  agy_exhausted: boolean;
  can_auto_resume: boolean;
  auto_resume: boolean;
  choice: string | null;
  resolved_by: "sidebar" | "chat" | "cli" | null;
  resumed_job_id: string | null;
  resolution_note: string | null;
  created_at: number;
  updated_at: number;
  resolved_at: number | null;
}

export interface QuotaDecisionsListPayload {
  decisions: QuotaDecisionRecord[];
  active_count: number;
  codex_healthy: boolean;
  agy_status: string;
}

export interface QuotaDecisionResolvePayload {
  outcome: "accepted" | "already_resolved" | "conflict" | "unavailable" | "stale" | "not_found";
  reason?: string | null;
  decision: QuotaDecisionRecord | null;
  cancelled_job?: boolean;
  updated_prefs?: boolean;
  next_hint?: string | null;
}

export interface UpdateCommitItem {
  sha: string;
  date: string;
  subject: string;
}

export interface UpdateStatusPayload {
  ok: boolean;
  supported?: boolean;
  updated?: boolean;
  update_mode?: "git" | "release";
  reason?: string;
  error?: string;
  current_version?: string;
  latest_version?: string;
  release_url?: string;
  repo_url?: string;
  published_at?: string;
  branch?: string;
  local_commit?: string;
  previous_commit?: string;
  remote_commit?: string;
  remote?: string;
  remote_branch?: string;
  upstream?: string;
  dirty?: boolean;
  dirty_count?: number;
  ahead_count?: number;
  behind_count?: number;
  has_update?: boolean;
  update_key?: string;
  can_fast_forward?: boolean;
  commits?: UpdateCommitItem[];
  changed_files?: string[];
  ui_updated?: boolean;
  backend_updated?: boolean;
  examples_updated?: boolean;
  restart_required?: boolean;
}

export interface HealthPayload {
  ok: boolean;
  server_version?: string;
  python_version?: string;
  protocol?: string;
  official_binary?: boolean;
  external_proxy?: boolean;
  telemetry_storage?: string;
  auth_mode?: string;
  codex_exe?: string | null;
  user_agent?: string | null;
  account?: { type?: string | null; plan_type?: string | null };
  configured_default_model?: string | null;
  configured_default_reasoning_effort?: string | null;
  model_count?: number;
  ui_bundles?: Record<string, { path: string; exists: boolean; size_bytes: number }>;
  warnings?: string[];
  errors?: string[];
}

export function escapeHtml(value: unknown): string {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function formatDuration(ms?: number | null): string {
  if (ms === undefined || ms === null || Number.isNaN(ms)) return "—";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const sec = ms / 1000;
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}m ${s}s`;
}

export function formatTokens(n?: number | null): string {
  if (n === undefined || n === null || Number.isNaN(n)) return "0";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}K`;
  return n.toLocaleString();
}

export function shortCwd(cwd?: string | null): string {
  if (!cwd) return "";
  const parts = cwd.replaceAll("\\", "/").split("/").filter(Boolean);
  if (parts.length <= 2) return cwd;
  return `…/${parts.slice(-2).join("/")}`;
}

export function projectBasename(cwd?: string | null): string {
  if (!cwd) return "";
  const parts = cwd.replaceAll("\\", "/").split("/").filter(Boolean);
  return parts.length ? parts[parts.length - 1] : "";
}

export function formatClockTime(timestamp: string | number): string {
  if (typeof timestamp === "number") {
    if (!Number.isFinite(timestamp) || timestamp <= 0) return "—";
    const ms = timestamp < 1e12 ? timestamp * 1000 : timestamp;
    const d = new Date(ms);
    if (Number.isNaN(d.getTime())) return "—";
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    const ss = String(d.getSeconds()).padStart(2, "0");
    return `${hh}:${mm}:${ss}`;
  }
  if (typeof timestamp !== "string") return "";
  return timestamp.match(/T(\d\d:\d\d:\d\d)/)?.[1] || timestamp;
}


export function applyThemeFromContext(ctx: HostContext | undefined): void {
  installFloatingTooltips();
  if (!ctx) return;
  if (ctx.theme) {
    applyDocumentTheme(ctx.theme);
    document.documentElement.dataset.theme = ctx.theme;
  }
  if (ctx.styles?.variables) {
    applyHostStyleVariables(ctx.styles.variables);
  }
  requestAnimationFrame(() => {
    document.documentElement.dataset.ready = "1";
  });
}

export function bindThemeLifecycle(app: App): void {
  app.onhostcontextchanged = (ctx) => applyThemeFromContext(ctx);
}

export function extractStructuredPayload<T = Record<string, any>>(toolResult: any): T | null {
  if (!toolResult) return null;
  if (toolResult.structuredContent && typeof toolResult.structuredContent === "object") {
    return toolResult.structuredContent as T;
  }
  const textBlock = Array.isArray(toolResult.content)
    ? toolResult.content.find((item: any) => item?.type === "text" && typeof item.text === "string")
    : null;
  if (!textBlock) return null;
  const raw: string = textBlock.text;
  const braceIdx = raw.indexOf("{");
  if (braceIdx === -1) return null;
  try {
    return JSON.parse(raw.slice(braceIdx)) as T;
  } catch {
    return null;
  }
}

const QUEUED_TOOL_APP_MARK = "__codexToolQueueInstalled";

export function installInFlightToolQueue(
  app: { callServerTool: (...args: any[]) => Promise<any> },
  maxConcurrent = 3,
): void {
  const tagged = app as Record<string, unknown>;
  if (tagged[QUEUED_TOOL_APP_MARK]) return;
  const limit = Math.max(1, Math.floor(maxConcurrent));
  const rawCall = app.callServerTool.bind(app);
  let active = 0;
  const pending: Array<() => void> = [];
  const pump = (): void => {
    while (active < limit && pending.length > 0) {
      const next = pending.shift();
      if (next) next();
    }
  };
  app.callServerTool = ((...args: any[]) =>
    new Promise((resolve, reject) => {
      const run = () => {
        active += 1;
        Promise.resolve()
          .then(() => rawCall(...args))
          .then(resolve, reject)
          .finally(() => {
            active -= 1;
            pump();
          });
      };
      if (active < limit) {
        run();
      } else {
        pending.push(run);
      }
    })) as typeof app.callServerTool;
  tagged[QUEUED_TOOL_APP_MARK] = true;
}

export const GITHUB_REPO_URL = "https://github.com/Dabuguo9jiaru/agy-codex-hub";

function normalizeToolErrorMessage(raw: string): string {
  const text = raw.trim();
  const notFound = text.match(/tool\s+[\\"]?([a-zA-Z0-9_:-]+)[\\"]?\s+not found on mcp server/i);
  if (notFound) {
    return getLang() === "zh"
      ? `后端尚未加载新工具「${notFound[1]}」，请先在 Antigravity 插件页停用并重新启用「AGY-Codex Hub」插件后再试。`
      : `The plugin backend has not loaded "${notFound[1]}" yet. Disable and re-enable the AGY-Codex Hub plugin in Antigravity and retry.`;
  }
  return text;
}

export function extractToolError(toolResult: any, caught?: unknown): string | null {
  if (toolResult && toolResult.isError) {
    const textBlock = Array.isArray(toolResult.content)
      ? toolResult.content.find((item: any) => item?.type === "text" && typeof item.text === "string")
      : null;
    if (textBlock?.text?.trim()) return normalizeToolErrorMessage(textBlock.text);
    return "Tool execution failed";
  }
  if (caught !== undefined) {
    if (caught instanceof Error && caught.message) return normalizeToolErrorMessage(caught.message);
    const text = String(caught || "").trim();
    if (text) return normalizeToolErrorMessage(text);
  }
  return null;
}

export interface ConfirmDialogOptions {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "danger" | "warn" | "primary";
}

let activeConfirmDialog: HTMLDialogElement | null = null;
let confirmDialogSeq = 0;

export function confirmDialog(options: ConfirmDialogOptions): Promise<boolean> {
  if (activeConfirmDialog) return Promise.resolve(false);
  const prevFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const seq = ++confirmDialogSeq;
  const titleId = `fg-confirm-title-${seq}`;
  const msgId = `fg-confirm-msg-${seq}`;
  const dialog = document.createElement("dialog");
  dialog.className = "fg-confirm-dialog";
  dialog.setAttribute("aria-modal", "true");
  dialog.setAttribute("aria-labelledby", titleId);
  dialog.setAttribute("aria-describedby", msgId);
  const confirmClass = options.tone === "primary" ? "btn btn-primary" : "btn btn-danger";
  const confirmText = options.confirmLabel || t("sbConfirmYes");
  const cancelText = options.cancelLabel || t("sbConfirmNo");

  dialog.innerHTML = `<div class="fg-confirm-card">
    <div class="fg-confirm-head">
      <h3 class="fg-confirm-title" id="${titleId}">${escapeHtml(options.title)}</h3>
      <button type="button" class="fg-confirm-close" data-dialog-action="cancel" aria-label="${escapeHtml(cancelText)}">×</button>
    </div>
    <p class="fg-confirm-msg" id="${msgId}">${escapeHtml(options.message)}</p>
    <div class="fg-confirm-foot">
      <button type="button" class="btn btn-subtle" data-dialog-action="cancel">${escapeHtml(cancelText)}</button>
      <button type="button" class="${confirmClass}" data-dialog-action="confirm">${escapeHtml(confirmText)}</button>
    </div>
  </div>`;

  activeConfirmDialog = dialog;
  document.body.appendChild(dialog);

  return new Promise<boolean>((resolve) => {
    let settled = false;
    const finish = (confirmed: boolean): void => {
      if (settled) return;
      settled = true;
      if (activeConfirmDialog === dialog) activeConfirmDialog = null;
      try {
        if (dialog.open) dialog.close();
      } catch {
        // Ignore close errors in restricted frames.
      }
      dialog.remove();
      if (prevFocus && prevFocus.isConnected && !prevFocus.hasAttribute("disabled")) {
        try {
          prevFocus.focus();
        } catch {
          // Ignore focus errors.
        }
      }
      resolve(confirmed);
    };

    dialog.addEventListener("close", () => finish(false));
    dialog.addEventListener("cancel", (ev) => {
      ev.preventDefault();
      finish(false);
    });
    dialog.addEventListener("click", (ev) => {
      if (ev.target === dialog) {
        finish(false);
        return;
      }
      const target = ev.target instanceof HTMLElement ? ev.target.closest<HTMLElement>("[data-dialog-action]") : null;
      if (!target) return;
      finish(target.dataset.dialogAction === "confirm");
    });

    try {
      if (typeof dialog.showModal === "function") {
        dialog.showModal();
      } else {
        dialog.setAttribute("open", "");
      }
    } catch {
      dialog.setAttribute("open", "");
    }
    const cancelBtn = dialog.querySelector<HTMLButtonElement>('[data-dialog-action="cancel"]:not(.fg-confirm-close)');
    cancelBtn?.focus();
  });
}

export function renderLangButton(): string {
  const lang = getLang();
  return `<button type="button" class="btn btn-subtle" data-toggle-lang aria-label="Switch language">${ICONS.globe}<span>${lang === "zh" ? "EN" : "中文"}</span></button>`;
}

export function renderGithubButton(): string {
  return `<button type="button" class="btn btn-subtle btn-icon-only" data-open-url="${escapeHtml(GITHUB_REPO_URL)}" title="${escapeHtml(t("githubEntryTitle"))}" aria-label="GitHub">${ICONS.github}</button>`;
}

export async function openExternalLink(app: App, url: string): Promise<void> {
  const target = (url || "").trim();
  if (!target) return;
  try {
    const caps = app.getHostCapabilities();
    if (caps?.openLinks) {
      const res = await app.openLink({ url: target });
      if (!res?.isError) return;
    }
  } catch {
    // Fall through to window.open / clipboard copy.
  }
  try {
    const opened = window.open(target, "_blank", "noopener,noreferrer");
    if (opened) return;
  } catch {
    // Sandboxed iframe may block window.open.
  }
  await copyWithFeedback(target, "URL");
}

const VALID_METRICS: ResetCreditMetric[] = [
  "primary_remaining_percent",
  "secondary_remaining_percent",
  "hours_to_5h_reset",
  "hours_to_weekly_reset",
  "reset_credits_available",
  "ordinary_usage_blocked",
];
const VALID_OPS: ResetCreditOp[] = ["lte", "lt", "gte", "gt", "eq"];

export function defaultConditionForMetric(metric: ResetCreditMetric, priority = 1): ResetCreditCondition {
  switch (metric) {
    case "primary_remaining_percent":
      return { metric, op: "lte", value: 5, priority };
    case "secondary_remaining_percent":
      return { metric, op: "lte", value: 15, priority };
    case "hours_to_5h_reset":
      return { metric, op: "lte", value: 1, priority };
    case "hours_to_weekly_reset":
      return { metric, op: "lte", value: 24, priority };
    case "reset_credits_available":
      return { metric, op: "gte", value: 1, priority };
    case "ordinary_usage_blocked":
      return { metric, op: "eq", value: 1, priority };
  }
}

export function buildLegacyScenarioFromPolicy(pol: Partial<ResetCreditPolicy>): ResetCreditScenario {
  const conds: ResetCreditCondition[] = [
    { metric: "primary_remaining_percent", op: "lte", value: Number(pol.min_5h_remaining_percent ?? 10), priority: 1 },
    { metric: "secondary_remaining_percent", op: "lte", value: Number(pol.min_weekly_remaining_percent ?? 20), priority: 1 },
  ];
  const hours = Number(pol.max_hours_to_weekly_reset ?? 24);
  if (hours > 0) {
    conds.push({ metric: "hours_to_weekly_reset", op: "lte", value: hours, priority: 2 });
  }
  return {
    id: "sc-1",
    name: "",
    enabled: true,
    priority: 1,
    conditions: conds,
  };
}

function normalizePriority(raw: unknown): number {
  const n = Math.round(Number(raw));
  return Number.isFinite(n) && n >= 1 && n <= 99 ? n : 1;
}

export function normalizeResetCreditPolicy(raw: Partial<ResetCreditPolicy> | null | undefined): ResetCreditPolicy {
  const src = raw || {};
  const min5h = Number(src.min_5h_remaining_percent ?? 10);
  const min7d = Number(src.min_weekly_remaining_percent ?? 20);
  const maxHours = Number(src.max_hours_to_weekly_reset ?? 24);
  const reserve = Number(src.min_reset_credits_reserve ?? 0);
  const rawScenarios = Array.isArray(src.scenarios) ? src.scenarios : [];
  const scenarios: ResetCreditScenario[] = rawScenarios.map((sc, idx) => ({
    id: typeof sc?.id === "string" && sc.id.trim() ? sc.id.trim() : `sc-${idx + 1}`,
    name: typeof sc?.name === "string" ? sc.name : "",
    enabled: sc?.enabled !== false,
    priority: normalizePriority((sc as Partial<ResetCreditScenario>)?.priority ?? 1),
    conditions: Array.isArray(sc?.conditions)
      ? sc.conditions
          .filter((c): c is ResetCreditCondition => Boolean(c && VALID_METRICS.includes(c.metric)))
          .map((c) => ({
            metric: c.metric,
            op: VALID_OPS.includes(c.op) ? c.op : "lte",
            value: Number.isFinite(Number(c.value)) ? Number(c.value) : 0,
            priority: normalizePriority((c as Partial<ResetCreditCondition>)?.priority ?? 1),
          }))
      : [],
  }));
  return {
    allow_model_auto_use: Boolean(src.allow_model_auto_use),
    allow_background_auto_use: Boolean(src.allow_background_auto_use),
    min_5h_remaining_percent: Number.isFinite(min5h) ? min5h : 10,
    min_weekly_remaining_percent: Number.isFinite(min7d) ? min7d : 20,
    max_hours_to_weekly_reset: Number.isFinite(maxHours) ? maxHours : 24,
    min_reset_credits_reserve: Number.isFinite(reserve) ? reserve : 0,
    scenarios: scenarios.length > 0 ? scenarios : [buildLegacyScenarioFromPolicy({
      min_5h_remaining_percent: min5h,
      min_weekly_remaining_percent: min7d,
      max_hours_to_weekly_reset: maxHours,
    })],
  };
}

function renderPriorityOptions(selected: number): string {
  const levels = [1, 2, 3, 4, 5, 6, 7, 8, 9];
  if (!levels.includes(selected) && selected >= 1 && selected <= 99) {
    levels.push(selected);
    levels.sort((a, b) => a - b);
  }
  return levels.map((p) => `<option value="${p}" ${selected === p ? "selected" : ""}>P${p}</option>`).join("");
}

export function renderResetScenarioBuilder(
  scenarios: ResetCreditScenario[],
  prefix: "sb" | "d",
): string {
  const metricOptions: [ResetCreditMetric, string][] = [
    ["primary_remaining_percent", t("sbMetric5hRem")],
    ["secondary_remaining_percent", t("sbMetric7dRem")],
    ["hours_to_5h_reset", t("sbMetric5hHours")],
    ["hours_to_weekly_reset", t("sbMetric7dHours")],
    ["reset_credits_available", t("sbMetricCredits")],
    ["ordinary_usage_blocked", t("sbMetricBlocked")],
  ];
  const opOptions: [ResetCreditOp, string][] = [
    ["lte", "≤"],
    ["lt", "<"],
    ["gte", "≥"],
    ["gt", ">"],
    ["eq", "="],
  ];

  const cards = scenarios
    .map((sc, sIdx) => {
      const scPri = normalizePriority(sc.priority);
      const condRows = sc.conditions
        .map((c, cIdx) => {
          const cPri = normalizePriority(c.priority);
          const maxVal = c.metric === "hours_to_weekly_reset" ? 168
            : c.metric === "hours_to_5h_reset" ? 5
            : c.metric === "ordinary_usage_blocked" ? 1
            : 100;
          const stepVal = c.metric.startsWith("hours_") ? "0.5" : "1";
          return `<div class="rc-cond-row" data-sc-idx="${sIdx}" data-cond-idx="${cIdx}">
            <select class="rc-select rc-pri mono" data-rc-cond-pri="${prefix}" data-sc-idx="${sIdx}" data-cond-idx="${cIdx}" title="${escapeHtml(t("sbPriorityTitle"))}">
              ${renderPriorityOptions(cPri)}
            </select>
            <select class="rc-select" data-rc-metric="${prefix}" data-sc-idx="${sIdx}" data-cond-idx="${cIdx}">
              ${metricOptions
                .map(([val, label]) => `<option value="${val}" ${c.metric === val ? "selected" : ""}>${escapeHtml(label)}</option>`)
                .join("")}
            </select>
            <select class="rc-select rc-op" data-rc-op="${prefix}" data-sc-idx="${sIdx}" data-cond-idx="${cIdx}">
              ${opOptions
                .map(([val, sym]) => `<option value="${val}" ${c.op === val ? "selected" : ""}>${sym}</option>`)
                .join("")}
            </select>
            <input class="rc-input mono tabular" type="number" min="0" max="${maxVal}" step="${stepVal}" value="${c.value}" data-rc-val="${prefix}" data-sc-idx="${sIdx}" data-cond-idx="${cIdx}" />
            <button type="button" class="btn btn-subtle rc-icon-btn" data-rc-del-cond="${prefix}" data-sc-idx="${sIdx}" data-cond-idx="${cIdx}" title="${escapeHtml(t("sbDelCondition"))}" ${sc.conditions.length <= 1 ? "disabled" : ""}>×</button>
          </div>`;
        })
        .join("");

      const divider = sIdx > 0
        ? `<div class="rc-or-divider"><span>${escapeHtml(t("sbScenarioOrDivider"))}</span></div>`
        : "";

      return `${divider}
      <div class="rc-scenario-card ${sc.enabled ? "" : "is-disabled"}" data-sc-card="${sIdx}">
        <div class="rc-scenario-head">
          <label class="rc-scenario-toggle">
            <input type="checkbox" data-rc-enabled="${prefix}" data-sc-idx="${sIdx}" ${sc.enabled ? "checked" : ""} />
            <span class="rc-scenario-badge">${escapeHtml(t("sbScenarioTitle", { n: sIdx + 1 }))}</span>
          </label>
          <select class="rc-select rc-pri mono" data-rc-sc-pri="${prefix}" data-sc-idx="${sIdx}" title="${escapeHtml(t("sbPriorityTitle"))}">
            ${renderPriorityOptions(scPri)}
          </select>
          <input type="text" class="rc-name-input" data-rc-name="${prefix}" data-sc-idx="${sIdx}" value="${escapeHtml(sc.name)}" placeholder="${escapeHtml(t("sbScenarioNamePh"))}" />
          <button type="button" class="btn btn-subtle rc-del-sc" data-rc-del-sc="${prefix}" data-sc-idx="${sIdx}" ${scenarios.length <= 1 ? "disabled" : ""}>${escapeHtml(t("sbDelScenario"))}</button>
        </div>
        <div class="rc-cond-list">${condRows}</div>
        <div class="rc-scenario-foot">
          <button type="button" class="btn btn-subtle" data-rc-add-cond="${prefix}" data-sc-idx="${sIdx}" ${sc.conditions.length >= 8 ? "disabled" : ""}>${escapeHtml(t("sbAddCondition"))}</button>
        </div>
      </div>`;
    })
    .join("");

  return `<div class="rc-builder" data-rc-builder="${prefix}">
    ${cards}
    <div class="rc-builder-actions">
      <button type="button" class="btn btn-subtle" data-rc-add-sc="${prefix}" ${scenarios.length >= 12 ? "disabled" : ""}>${escapeHtml(t("sbAddScenario"))}</button>
      <button type="button" class="btn btn-subtle" data-rc-preset="5h" data-rc-prefix="${prefix}" ${scenarios.length >= 12 ? "disabled" : ""}>${escapeHtml(t("sbPreset5hLow"))}</button>
      <button type="button" class="btn btn-subtle" data-rc-preset="7d" data-rc-prefix="${prefix}" ${scenarios.length >= 12 ? "disabled" : ""}>${escapeHtml(t("sbPresetWeeklyLow"))}</button>
    </div>
  </div>`;
}

export function sortResetConditionsByPriority(conditions: ResetCreditCondition[]): void {
  conditions.sort((a, b) => normalizePriority(a.priority) - normalizePriority(b.priority));
}

export function sortResetScenariosByPriority(scenarios: ResetCreditScenario[]): void {
  scenarios.sort((a, b) => normalizePriority(a.priority) - normalizePriority(b.priority));
}

export function syncResetScenariosFromDom(
  scenarios: ResetCreditScenario[],
  prefix: "sb" | "d",
): void {
  const rootEl = document.querySelector(`[data-rc-builder="${prefix}"]`);
  if (!rootEl) return;
  scenarios.forEach((sc, sIdx) => {
    const enEl = rootEl.querySelector(`input[data-rc-enabled="${prefix}"][data-sc-idx="${sIdx}"]`) as HTMLInputElement | null;
    if (enEl) sc.enabled = enEl.checked;
    const scPriEl = rootEl.querySelector(`select[data-rc-sc-pri="${prefix}"][data-sc-idx="${sIdx}"]`) as HTMLSelectElement | null;
    if (scPriEl) sc.priority = normalizePriority(scPriEl.value);
    const nameEl = rootEl.querySelector(`input[data-rc-name="${prefix}"][data-sc-idx="${sIdx}"]`) as HTMLInputElement | null;
    if (nameEl) sc.name = nameEl.value;
    sc.conditions.forEach((cond, cIdx) => {
      const cPriEl = rootEl.querySelector(`select[data-rc-cond-pri="${prefix}"][data-sc-idx="${sIdx}"][data-cond-idx="${cIdx}"]`) as HTMLSelectElement | null;
      const mEl = rootEl.querySelector(`select[data-rc-metric="${prefix}"][data-sc-idx="${sIdx}"][data-cond-idx="${cIdx}"]`) as HTMLSelectElement | null;
      const oEl = rootEl.querySelector(`select[data-rc-op="${prefix}"][data-sc-idx="${sIdx}"][data-cond-idx="${cIdx}"]`) as HTMLSelectElement | null;
      const vEl = rootEl.querySelector(`input[data-rc-val="${prefix}"][data-sc-idx="${sIdx}"][data-cond-idx="${cIdx}"]`) as HTMLInputElement | null;
      if (cPriEl) cond.priority = normalizePriority(cPriEl.value);
      if (mEl && VALID_METRICS.includes(mEl.value as ResetCreditMetric)) {
        cond.metric = mEl.value as ResetCreditMetric;
      }
      if (oEl && VALID_OPS.includes(oEl.value as ResetCreditOp)) {
        cond.op = oEl.value as ResetCreditOp;
      }
      if (vEl && vEl.value.trim() !== "" && Number.isFinite(Number(vEl.value))) {
        cond.value = Number(vEl.value);
      }
    });
  });
}

export function formatQuotaWindowShort(windowMinutes?: number | null, fallback = ""): string {
  if (typeof windowMinutes !== "number" || !Number.isFinite(windowMinutes) || windowMinutes <= 0) {
    return fallback;
  }
  const mins = Math.round(windowMinutes);
  if (mins >= 2880 && mins % 1440 === 0) return `${mins / 1440}d`;
  if (mins % 60 === 0) return `${mins / 60}h`;
  return `${mins}m`;
}

export function formatQuotaWindowTitle(windowMinutes?: number | null, fallbackLabel = ""): string {
  if (typeof windowMinutes !== "number" || !Number.isFinite(windowMinutes) || windowMinutes <= 0) {
    return fallbackLabel;
  }
  const mins = Math.round(windowMinutes);
  if (mins === 300) return t("quota5h");
  if (mins === 10080) return t("quotaWeekly");
  const short = formatQuotaWindowShort(mins, "");
  return getLang() === "zh" ? `${short} 额度窗口` : `${short} Quota Window`;
}

function formatCompactCountdown(resetsAt?: number | null): string {
  if (!resetsAt || !Number.isFinite(resetsAt)) return "";
  const diff = Math.max(0, Math.floor(resetsAt - Date.now() / 1000));
  if (diff <= 0) return "";
  const d = Math.floor(diff / 86400);
  const h = Math.floor((diff % 86400) / 3600);
  const m = Math.floor((diff % 3600) / 60);
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${Math.max(1, m)}m`;
}

function accQuotaBarTone(rem: number | null): "ok" | "info" | "warn" | "err" {
  return resolveQuotaTone(rem).level;
}

function renderAccQuotaMiniBox(
  title: string,
  rem: number | null | undefined,
  resetsAt: number | null | undefined,
  estimatedReset: boolean,
): string {
  if (estimatedReset) {
    return `<div class="acc-q-box is-reset">
      <div class="acc-q-head">
        <span class="acc-q-title"><span class="acc-q-dot is-ok"></span>${escapeHtml(title)}</span>
        <span class="acc-q-reset-tag">${escapeHtml(t("accEstResetTag"))}</span>
      </div>
      <div class="acc-q-bar"><div class="acc-q-fill is-ok" style="width:100%"></div></div>
      <div class="acc-q-foot mono tabular"><span>100%</span><span>${escapeHtml(t("accSnapshotPending"))}</span></div>
    </div>`;
  }
  const hasVal = typeof rem === "number" && Number.isFinite(rem);
  const clamped = hasVal ? Math.max(0, Math.min(100, Math.round(rem))) : null;
  const tone = accQuotaBarTone(clamped);
  const countdown = formatCompactCountdown(resetsAt);
  return `<div class="acc-q-box">
    <div class="acc-q-head">
      <span class="acc-q-title"><span class="acc-q-dot is-${tone}"></span>${escapeHtml(title)}</span>
      <span class="acc-q-meta mono tabular">
        ${countdown ? `<span class="acc-q-cd">${escapeHtml(countdown)}</span>` : ""}
        <span class="acc-q-pct is-${tone}">${clamped !== null ? `${clamped}%` : "—"}</span>
      </span>
    </div>
    <div class="acc-q-bar"><div class="acc-q-fill is-${tone}" style="width:${clamped !== null ? clamped : 0}%"></div></div>
  </div>`;
}

export function shortenTierBadge(raw: string | null | undefined): string {
  const s = (raw || "").trim();
  if (!s) return "";
  if (/google\s+ai\s+ultra/i.test(s)) return "ULTRA";
  if (/google\s+ai\s+pro/i.test(s)) return "AI PRO";
  if (/google\s+one/i.test(s)) return "ONE";
  return s.length <= 12 ? s.toUpperCase() : s.slice(0, 12).toUpperCase();
}

export interface AccountSummaryBarOptions {
  drawerId: "agy" | "accounts";
  isOpen: boolean;
  title: string;
  groupLabel: string;
  available: boolean;
  unavailableText: string;
  emptyText: string;
  accountLabel: string | null;
  planBadge: string | null;
  pct5h: number | null;
  pct7d: number | null;
  autoBadge?: { label: string; cls: string } | null;
  extraChipsHtml?: string;
  alertTone?: "warn" | "err" | null;
  actionLabel: string;
}

export function clampQuotaRaw(val: number | null | undefined): number | null {
  if (typeof val !== "number" || !Number.isFinite(val)) return null;
  return Math.max(0, Math.min(100, val));
}

export function formatQuotaPct(val: number | null | undefined): string {
  const raw = clampQuotaRaw(val);
  if (raw === null) return "—";
  if (raw <= 0) return "0";
  if (raw < 5) {
    const floored = Math.floor(raw * 100) / 100;
    return floored <= 0 ? "<0.01" : String(floored);
  }
  return String(Math.round(raw));
}

export interface QuotaToneMeta {
  level: "ok" | "info" | "warn" | "err";
  cls: "is-ok" | "is-info" | "is-warn" | "is-err";
  barCls: "q-ok" | "q-info" | "q-warn" | "q-err";
  chipCls: "is-q-ok" | "is-q-info" | "is-q-warn" | "is-q-err";
  color: string;
}

export function resolveQuotaTone(remainingPct: number | null | undefined): QuotaToneMeta {
  const raw = clampQuotaRaw(remainingPct);
  if (raw === null || raw >= 80) {
    return { level: "ok", cls: "is-ok", barCls: "q-ok", chipCls: "is-q-ok", color: "var(--fg-ok)" };
  }
  if (raw >= 45) {
    return { level: "info", cls: "is-info", barCls: "q-info", chipCls: "is-q-info", color: "var(--fg-info)" };
  }
  if (raw >= 15) {
    return { level: "warn", cls: "is-warn", barCls: "q-warn", chipCls: "is-q-warn", color: "var(--fg-warn)" };
  }
  return { level: "err", cls: "is-err", barCls: "q-err", chipCls: "is-q-err", color: "var(--fg-err)" };
}

export function formatWindowLastResetLabel(
  resetsAt: number | null | undefined,
  windowMinutes: number | null | undefined,
  isWeekly: boolean,
): string {
  if (typeof resetsAt !== "number" || !Number.isFinite(resetsAt) || resetsAt <= 0) return "";
  const nowSec = Math.floor(Date.now() / 1000);
  if (resetsAt <= nowSec) return "";
  const mins =
    typeof windowMinutes === "number" && Number.isFinite(windowMinutes) && windowMinutes > 0
      ? windowMinutes
      : isWeekly
        ? 7 * 24 * 60
        : 5 * 60;
  const lastTs = resetsAt - mins * 60;
  if (lastTs <= 0) return "";
  const d = new Date(lastTs * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return t("quotaLastResetAt", { time: stamp });
}

export function renderAccountSummaryBar(opts: AccountSummaryBarOptions): string {
  let chips = "";
  if (!opts.available) {
    chips = `<span class="sb-chip">${escapeHtml(opts.unavailableText)}</span>`;
  } else if (opts.accountLabel) {
    const plan = shortenTierBadge(opts.planBadge);
    const planChip = plan ? `<span class="sb-chip sb-chip-tier is-custom">${escapeHtml(plan)}</span>` : "";
    const fmtPct = (label: string, val: number | null, extraCls = ""): string => {
      const raw = clampQuotaRaw(val);
      if (raw === null) {
        return `<span class="sb-chip sb-chip-quota ${extraCls} mono tabular">${escapeHtml(label)} —</span>`;
      }
      const toneCls = resolveQuotaTone(raw).chipCls;
      return `<span class="sb-chip sb-chip-quota ${extraCls} mono tabular ${toneCls}">${escapeHtml(label)} ${formatQuotaPct(raw)}%</span>`;
    };
    const autoChip =
      opts.autoBadge && !opts.alertTone
        ? `<span class="sb-chip sb-chip-auto ${opts.autoBadge.cls === "is-ok" ? "is-on" : opts.autoBadge.cls === "is-warn" ? "is-warn" : "is-off"}">${escapeHtml(opts.autoBadge.label)}</span>`
        : "";
    const extra = opts.extraChipsHtml || "";
    chips = `<span class="sb-chip sb-chip-account is-on" title="${escapeHtml(opts.accountLabel)}"><span class="sb-chip-dot"></span><span class="sb-chip-text">${escapeHtml(opts.accountLabel)}</span></span>${planChip}${fmtPct("5H", opts.pct5h, "sb-chip-5h")}${fmtPct("7D", opts.pct7d, "sb-chip-7d")}${extra}${autoChip}`;
  } else {
    chips = `<span class="sb-chip">${escapeHtml(opts.emptyText)}</span>${opts.extraChipsHtml || ""}`;
  }
  const alertCls = !opts.isOpen && opts.alertTone === "err"
    ? " is-alert-err"
    : !opts.isOpen && opts.alertTone === "warn"
      ? " is-alert-warn"
      : "";
  const hasAlertCls = opts.alertTone ? " has-alert" : "";
  return `<button type="button" class="sb-group-bar ${opts.isOpen ? "is-open" : ""}${alertCls}${hasAlertCls}" data-drawer="${opts.drawerId}" title="${escapeHtml(opts.title)}">
    <span class="sb-group-main">
      <span class="sb-group-label">${escapeHtml(opts.groupLabel)}</span>
      ${chips}
    </span>
    <span class="sb-group-action">${escapeHtml(opts.actionLabel)}</span>
  </button>`;
}

function codexAutoStatusMeta(auto: CodexAutoSwitchState): { label: string; cls: string } {
  switch (auto.status) {
    case "watching": return { label: t("agyAutoStatusWatching"), cls: "is-ok" };
    case "blocked_no_candidates": return { label: t("agyAutoStatusNoCandidates"), cls: "is-warn" };
    case "cooldown": return { label: t("agyAutoStatusCooldown"), cls: "is-warn" };
    case "waiting_idle": return { label: t("agyAutoStatusWaitingIdle"), cls: "is-accent" };
    default: return { label: t("agyAutoStatusDisabled"), cls: "is-warn" };
  }
}

function codexSelectionReasonText(reason: string): string {
  switch (reason) {
    case "earliest_weekly_reset": return t("agyReasonEarliestWeekly");
    case "earliest_five_hour_reset": return t("agyReasonEarliest5h");
    case "highest_weekly_balance": return t("agyReasonHighestWeekly");
    case "highest_five_hour_balance": return t("agyReasonHighest5h");
    case "warmed_5h_window": return t("codexReasonWarmed5hWindow");
    case "priority": return t("codexReasonPriority");
    case "pool_order": return t("codexReasonPoolOrder");
    default: return t("agyReasonOnlyCandidate");
  }
}

function codexEventOutcomeText(outcome: string): string {
  switch (outcome) {
    case "switched": return t("codexOutcomeSwitched");
    case "blocked": return t("agyOutcomeBlocked");
    default: return t("agyOutcomeFailed");
  }
}

const SCOPED_REDEEM_KEY_STORAGE = "codex_mcp_pending_redeem_key";

export function loadScopedPendingRedeemKey(accountId: string | null | undefined): string | null {
  const aid = (accountId || "").trim();
  if (!aid) return null;
  try {
    const raw = window.localStorage.getItem(SCOPED_REDEEM_KEY_STORAGE);
    if (!raw || !raw.trim()) return null;
    if (raw.trim().startsWith("{")) {
      const parsed = JSON.parse(raw) as { key?: unknown; account_id?: unknown };
      if (typeof parsed.key === "string" && parsed.key.trim() && parsed.account_id === aid) {
        return parsed.key.trim();
      }
      return null;
    }
    // Legacy unscoped key cannot safely be attributed to a specific account in multi-account pools.
    window.localStorage.removeItem(SCOPED_REDEEM_KEY_STORAGE);
    return null;
  } catch {
    return null;
  }
}

export function saveScopedPendingRedeemKey(key: string | null, accountId: string | null | undefined): void {
  try {
    const aid = (accountId || "").trim();
    if (key && key.trim() && aid) {
      window.localStorage.setItem(SCOPED_REDEEM_KEY_STORAGE, JSON.stringify({ key: key.trim(), account_id: aid }));
    } else {
      window.localStorage.removeItem(SCOPED_REDEEM_KEY_STORAGE);
    }
  } catch {
    // Ignore storage errors in sandboxed frames.
  }
}

export function renderExternalSchedulesBanner(
  ext: ExternalSchedulesSummary | null | undefined,
  provider: "agy" | "codex",
): string {
  if (!ext) return "";
  const tasks = Array.isArray(ext.tasks) ? ext.tasks : [];
  if (ext.warmup_redundant && ext.daily_active_count > 0) {
    const title = t(provider === "agy" ? "warmupExtRedundantAgyTitle" : "warmupExtRedundantCodexTitle", {
      n: ext.daily_active_count,
    });
    const shown = tasks
      .filter((item) => item.enabled === true && item.covers_daily)
      .slice(0, 3)
      .map((item) => {
        const sched = item.schedule_label ? ` · ${item.schedule_label}` : "";
        return `<span class="warmup-ext-chip is-ok">${escapeHtml(`${item.name}${sched}`)}</span>`;
      })
      .join("");
    return `<div class="warmup-ext-banner is-ok" role="status">
      <div class="warmup-ext-title">✓ ${escapeHtml(title)}</div>
      ${shown ? `<div class="warmup-ext-list">${shown}</div>` : ""}
    </div>`;
  }
  if (ext.total_count > 0 && tasks.length > 0) {
    const title = t("warmupExtPartialTitle", { n: ext.total_count });
    const shown = tasks
      .slice(0, 3)
      .map((item) => {
        const statusTag =
          item.enabled === true
            ? t("warmupExtStatusActive")
            : item.enabled === false
              ? t("warmupExtStatusPaused")
              : t("warmupExtStatusOffline");
        const sched = item.schedule_label ? ` · ${item.schedule_label}` : "";
        return `<span class="warmup-ext-chip">${escapeHtml(`${item.name}${sched} (${statusTag})`)}</span>`;
      })
      .join("");
    return `<div class="warmup-ext-banner is-info" role="status">
      <div class="warmup-ext-title">${escapeHtml(title)}</div>
      <div class="warmup-ext-list">${shown}</div>
    </div>`;
  }
  return `<div class="warmup-ext-banner is-empty">${escapeHtml(
    t(provider === "agy" ? "warmupExtEmptyAgy" : "warmupExtEmptyCodex"),
  )}</div>`;
}

function formatCodexResetLine(
  resetsAt: number | null | undefined,
  estReset: boolean,
): string {
  if (estReset) return t("agyResetPassed");
  if (typeof resetsAt !== "number" || !Number.isFinite(resetsAt) || resetsAt <= 0) return t("agyResetUnknown");
  const nowSec = Date.now() / 1000;
  const diffSec = resetsAt - nowSec;
  if (diffSec <= 0) return t("agyResetPassed");
  const compact = formatCompactCountdown(resetsAt);
  if (!compact) return t("agyResetUnknown");
  const nowDate = new Date(nowSec * 1000);
  const resetDate = new Date(resetsAt * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  const sameDay =
    nowDate.getFullYear() === resetDate.getFullYear() &&
    nowDate.getMonth() === resetDate.getMonth() &&
    nowDate.getDate() === resetDate.getDate();
  const at = sameDay
    ? `${pad(resetDate.getHours())}:${pad(resetDate.getMinutes())}`
    : `${pad(resetDate.getMonth() + 1)}/${pad(resetDate.getDate())} ${pad(resetDate.getHours())}:${pad(resetDate.getMinutes())}`;
  return t("codexResetAtWithCountdown", { at, eta: compact });
}

export function renderCodexAccountBadge(accountId?: string | null, bindingMode?: string | null): string {
  const id = typeof accountId === "string" ? accountId.trim() : "";
  if (!id) return "";
  const isPinned = bindingMode === "pinned";
  const cls = isPinned ? "pill pill-info mono" : "pill mono";
  return `<span class="${cls}" title="${escapeHtml(isPinned ? `${t("accSessionPinnedBadge")}: ${id}` : id)}">@${escapeHtml(id)}</span>`;
}

export function renderSeamlessRouteBadge(
  routing?: RouteSwitchPayload | null,
  accounts?: CodexAccountEntry[] | null,
): string {
  if (!routing?.switched || !routing.from_account_id || !routing.to_account_id) return "";
  const labelOf = (id: string): string => {
    const acc = (accounts || []).find((a) => a.id === id);
    return (acc ? formatAccountDisplayName(acc.name, acc.email, acc.id, acc.label) : id) || id;
  };
  const label = t("routerSwitchedBadge", {
    from: labelOf(routing.from_account_id),
    to: labelOf(routing.to_account_id),
  });
  return `<span class="pill pill-ok mono" title="${escapeHtml(label)}">${escapeHtml(label)}</span>`;
}

export function formatAccountDisplayName(
  name: string | null | undefined,
  email: string | null | undefined,
  fallbackId?: string | null,
  label?: string | null,
): string {
  const cleanName = (name || "").trim();
  const cleanEmail = (email || "").trim();
  const cleanLabel = (label || "").trim();
  const stripEmail = (raw: string): string => {
    const at = raw.indexOf("@");
    return at > 0 ? raw.slice(0, at) : raw;
  };
  if (cleanName && cleanName.toLowerCase() !== "default" && !cleanName.startsWith("Default (")) {
    return cleanName.includes("@") ? stripEmail(cleanName) : cleanName;
  }
  if (cleanLabel && cleanLabel.toLowerCase() !== "default" && !cleanLabel.startsWith("Default (")) {
    return cleanLabel.includes("@") ? stripEmail(cleanLabel) : cleanLabel;
  }
  if (cleanEmail) {
    return stripEmail(cleanEmail);
  }
  return (fallbackId || "?").trim() || "?";
}

export function resolveRankPillTone(
  switchGroup: string | null | undefined,
  opts?: { isExhausted?: boolean; isPaused?: boolean; isAssumedReset?: boolean },
): "is-accent" | "is-info" | "is-warn" | "is-err" {
  if (opts?.isExhausted || switchGroup === "weekly_exhausted") return "is-err";
  if (switchGroup === "tail_fallback" || switchGroup === "low_weekly_warning") return "is-warn";
  if (switchGroup === "five_hour_limited" || opts?.isPaused) return "is-info";
  if (switchGroup === "ready" || switchGroup === "assumed_reset" || opts?.isAssumedReset) return "is-accent";
  return "is-info";
}

export function renderAccountPoolPanel(
  pool: AccountPoolPayload | null,
  rotationEnabled: boolean,
  busy: boolean,
  prefix: "sb" | "d",
  opts: {
    activeQuota?: QuotaPayload | null;
    proactiveEarliestReset?: boolean;
    bufferPct?: number;
    autoSwitchSaving?: boolean;
    autoDetailsOpen?: boolean;
    warmupDetailsOpen?: boolean;
    warmupDraft?: DailyWarmupConfig | null;
    warmupSaving?: boolean;
    warmupRunning?: boolean;
    error?: string | null;
    loading?: boolean;
    sessionBinding?: {
      sessionKey?: string | null;
      mode: "pinned" | "follow_global";
      pinnedAccountId?: string | null;
      effectiveAccountId?: string | null;
      status?: string;
      canBind?: boolean;
    } | null;
  } = {},
): string {
  const isWide = prefix === "d";
  const accounts = pool?.accounts || [];
  const total = pool?.total_accounts ?? accounts.length;
  const healthy = pool?.healthy_accounts ?? 0;
  const multi = accounts.length >= 2;
  const rawLiveQ = opts.activeQuota?.available ? opts.activeQuota : null;
  const liveQuotaAccountId =
    typeof rawLiveQ?.account_id === "string" && rawLiveQ.account_id.trim()
      ? rawLiveQ.account_id.trim()
      : null;

  const autoState: CodexAutoSwitchState = pool?.auto_switch || {
    enabled: rotationEnabled,
    proactive_earliest_reset: Boolean(opts.proactiveEarliestReset),
    status: !rotationEnabled ? "disabled" : multi ? "watching" : "blocked_no_candidates",
    reason_code: null,
    cooldown_until: null,
    next_candidate: null,
    last_event: null,
  };
  const effectiveEnabled = Boolean(rotationEnabled);
  const effectiveProactive = Boolean(opts.proactiveEarliestReset ?? autoState.proactive_earliest_reset);
  const effectiveAuto: CodexAutoSwitchState = {
    ...autoState,
    enabled: effectiveEnabled,
    proactive_earliest_reset: effectiveProactive,
    status: !effectiveEnabled ? "disabled" : autoState.status === "disabled" ? (multi ? "watching" : "blocked_no_candidates") : autoState.status,
  };
  const autoMeta = codexAutoStatusMeta(effectiveAuto);
  const autoSaving = Boolean(opts.autoSwitchSaving || busy);

  const rawBuffer =
    typeof opts.bufferPct === "number" && Number.isFinite(opts.bufferPct)
      ? opts.bufferPct
      : typeof autoState.low_quota_threshold_percent === "number" && Number.isFinite(autoState.low_quota_threshold_percent)
        ? autoState.low_quota_threshold_percent
        : 5;
  const bufferPct = Math.max(0, Math.min(50, rawBuffer));
  const effBufferRaw =
    typeof autoState.effective_low_quota_threshold_percent === "number" &&
    Number.isFinite(autoState.effective_low_quota_threshold_percent)
      ? Math.max(bufferPct, Math.min(50, autoState.effective_low_quota_threshold_percent))
      : bufferPct;
  const autoMetaLines: string[] = [];
  if (effectiveAuto.next_candidate) {
    const candLabel = effectiveAuto.next_candidate.email || effectiveAuto.next_candidate.label;
    autoMetaLines.push(
      `<div>${escapeHtml(t("agyAutoNextCandidate", { email: candLabel, reason: codexSelectionReasonText(effectiveAuto.next_candidate.selection_reason) }))}</div>`,
    );
  } else if (effectiveEnabled) {
    autoMetaLines.push(`<div>${escapeHtml(t("codexAutoNoCandidate"))}</div>`);
  }
  if (effectiveAuto.upcoming_reset && typeof effectiveAuto.upcoming_reset.weekly_resets_at === "number") {
    const upLabel = effectiveAuto.upcoming_reset.email || effectiveAuto.upcoming_reset.label || effectiveAuto.upcoming_reset.id || "—";
    const cd = formatCompactCountdown(effectiveAuto.upcoming_reset.weekly_resets_at) || "—";
    autoMetaLines.push(
      `<div>${escapeHtml(t("agyAutoUpcomingReset", { email: upLabel, time: cd }))}</div>`,
    );
  }
  if (effectiveAuto.fallback_candidate) {
    const fbLabel = effectiveAuto.fallback_candidate.email || effectiveAuto.fallback_candidate.label;
    const rawFb = effectiveAuto.fallback_candidate.weekly_remaining_percent;
    const fbPct = formatQuotaPct(typeof rawFb === "number" && Number.isFinite(rawFb) ? rawFb : 1);
    autoMetaLines.push(
      `<div>${escapeHtml(t("agyAutoFallbackCandidate", { email: fbLabel, pct: fbPct }))}</div>`,
    );
  }
  if (effectiveAuto.status === "cooldown" && typeof effectiveAuto.cooldown_until === "number") {
    autoMetaLines.push(`<div>${escapeHtml(t("agyAutoCooldownUntil", { time: formatClockTime(effectiveAuto.cooldown_until) }))}</div>`);
  }
  if (typeof pool?.manual_pin_until === "number" && pool.manual_pin_until > Date.now() / 1000) {
    autoMetaLines.push(`<div>${escapeHtml(t("codexManualPinUntil", { time: formatClockTime(pool.manual_pin_until) }))}</div>`);
  }
  if (effectiveAuto.last_event) {
    const evTarget = effectiveAuto.last_event.target_email || effectiveAuto.last_event.target_label || "—";
    const evAge = formatRelativeAge(effectiveAuto.last_event.at) || t("agyUpdatedJustNow");
    autoMetaLines.push(
      `<div>${escapeHtml(t("agyAutoLastEvent", { target: evTarget, outcome: codexEventOutcomeText(effectiveAuto.last_event.outcome), age: evAge }))}</div>`,
    );
  }

  const autoDetailsOpen = Boolean(opts.autoDetailsOpen);
  const drainMode = bufferPct <= 0;
  const bufferPillHtml = drainMode
    ? `<span class="agy-pill is-accent">${escapeHtml(t("autoBufferDrainChip"))}</span>`
    : effBufferRaw > bufferPct
      ? `<span class="agy-pill is-info mono tabular" title="5H ≤${bufferPct}% + ${effBufferRaw - bufferPct}%">${escapeHtml(`5H ≤${effBufferRaw}%`)}</span>`
      : `<span class="agy-pill is-info mono tabular">5H ≤${bufferPct}%</span>`;
  const shortCodexCand = effectiveAuto.next_candidate
    ? (effectiveAuto.next_candidate.email || effectiveAuto.next_candidate.label).split("@")[0] ||
      effectiveAuto.next_candidate.label
    : null;
  const autoSummaryChips: string[] = [];
  if (effectiveEnabled && effectiveProactive && !drainMode) {
    autoSummaryChips.push(`<span class="agy-pill is-warn">${escapeHtml(t("agyAutoProactiveChip"))}</span>`);
  }
  if (shortCodexCand) {
    autoSummaryChips.push(
      `<span class="agy-pill is-accent" title="${escapeHtml(effectiveAuto.next_candidate?.email || effectiveAuto.next_candidate?.label || "")}">${escapeHtml(t("agyAutoNextShort", { name: shortCodexCand }))}</span>`,
    );
  } else if (effectiveAuto.fallback_candidate) {
    autoSummaryChips.push(
      `<span class="agy-pill is-warn" title="${escapeHtml(effectiveAuto.fallback_candidate.email || effectiveAuto.fallback_candidate.label)}">${escapeHtml(t("agyTailFallbackBadge"))}</span>`,
    );
  }
  const autoBodyHtml = autoDetailsOpen
    ? `<div class="agy-adv-panel">
        <div class="agy-toggle-desc">${escapeHtml(drainMode ? t("codexAutoEnableDescDrain") : t("codexAutoEnableDesc"))}</div>
        ${autoSummaryChips.length ? `<div class="agy-auto-chips">${autoSummaryChips.join("")}</div>` : ""}
        <div class="agy-toggle-row ${effectiveEnabled && !drainMode ? "" : "is-disabled"}">
          <div class="agy-toggle-text">
            <span class="agy-toggle-label">${escapeHtml(t("codexAutoProactiveLabel"))}</span>
            <span class="agy-toggle-desc">${escapeHtml(drainMode ? t("agyAutoProactiveDrainNote") : t("codexAutoProactiveDesc"))}</span>
          </div>
          <button type="button" class="agy-switch" role="switch" aria-checked="${effectiveProactive && !drainMode}" aria-label="${escapeHtml(t("codexAutoProactiveLabel"))}" data-codex-proactive-toggle="${prefix}" ${!effectiveEnabled || drainMode || autoSaving ? "disabled" : ""}>
            <span class="agy-switch-thumb"></span>
          </button>
        </div>
        <div class="agy-toggle-row ${effectiveEnabled ? "" : "is-disabled"}">
          <div class="agy-toggle-text">
            <span class="agy-toggle-label">${escapeHtml(t("codexAutoBufferLabel"))}</span>
            <span class="agy-toggle-desc">${escapeHtml(t("codexAutoBufferDesc"))}</span>
          </div>
          <div class="agy-buffer-controls">
            <input type="number" min="0" max="50" step="any" class="agy-buffer-input" data-codex-buffer-input="${prefix}" value="${bufferPct}" ${!effectiveEnabled || autoSaving ? "disabled" : ""} />
            <span class="agy-buffer-unit">%</span>
            <button type="button" class="btn btn-subtle agy-buffer-save" data-codex-buffer-save="${prefix}" ${!effectiveEnabled || autoSaving ? "disabled" : ""}>${escapeHtml(t("agyAutoBufferSave"))}</button>
          </div>
        </div>
        ${autoMetaLines.length ? `<div class="agy-auto-meta">${autoMetaLines.join("")}</div>` : ""}
      </div>`
    : "";
  const autoCardHtml = `<section class="agy-auto-card">
    <div class="agy-auto-head">
      <div class="agy-auto-head-left">
        <span class="agy-auto-title">${ICONS.bolt}<span>${escapeHtml(t("codexAutoTitle"))}</span></span>
        <span class="agy-pill ${autoMeta.cls}">${escapeHtml(autoMeta.label)}</span>
        ${effectiveEnabled ? `<span class="agy-pill is-ok">${escapeHtml(t("codexAutoRouterBadge"))}</span>` : ""}
        ${bufferPillHtml}
      </div>
      <div class="agy-auto-head-right">
        <button type="button" class="agy-adv-btn ${autoDetailsOpen ? "is-open" : ""}" data-codex-auto-details="${prefix}" aria-expanded="${autoDetailsOpen}">
          <span>${escapeHtml(autoDetailsOpen ? t("codexCardDetailsHide") : t("codexCardDetailsBtn"))}</span>
          <span aria-hidden="true">${autoDetailsOpen ? "▴" : "▾"}</span>
        </button>
        <button type="button" class="agy-switch" role="switch" aria-checked="${effectiveEnabled}" aria-label="${escapeHtml(t("codexAutoEnableLabel"))}" data-codex-auto-toggle="${prefix}" ${autoSaving ? "disabled" : ""}>
          <span class="agy-switch-thumb"></span>
        </button>
      </div>
    </div>
    ${autoBodyHtml}
  </section>`;

  const warmupStatus = pool?.warmup || null;
  const savedWarmup = normalizeWarmupDraft(warmupStatus?.config);
  const warmupTargetSet = new Set(warmupStatus?.target_account_ids || []);
  const warmupCardHtml = renderCodexWarmupCard({
    prefix,
    accounts,
    warmupStatus,
    busy,
    state: {
      warmupDraft: opts.warmupDraft ?? null,
      warmupDetailsOpen: Boolean(opts.warmupDetailsOpen),
      warmupSaving: Boolean(opts.warmupSaving),
      warmupRunning: Boolean(opts.warmupRunning),
    },
  });

  const nextCodexId = effectiveAuto.next_candidate?.account_id || pool?.best_account_id || null;
  const fallbackCodexId = effectiveAuto.fallback_candidate?.account_id || null;
  const orderedCodexAccounts = [...accounts].sort((a, b) => {
    if (typeof a.switch_rank === "number" && typeof b.switch_rank === "number" && a.switch_rank !== b.switch_rank) {
      return a.switch_rank - b.switch_rank;
    }
    const rankOf = (acc: CodexAccountEntry): number => {
      if (acc.is_active) return 0;
      if (!acc.enabled || !acc.has_auth) return 8;
      if (acc.auto_switch_enabled === false) return 7;
      const wRem = acc.effective_secondary_remaining ?? acc.secondary_remaining_percent;
      if (typeof wRem !== "number") return 8;
      if (acc.weekly_exhausted && !acc.secondary_estimated_reset) return 6;
      if (acc.paused && !acc.primary_estimated_reset) return 5;
      const isTail = wRem > 0 && wRem < 5 && !acc.secondary_estimated_reset;
      if (isTail || (fallbackCodexId && acc.id === fallbackCodexId)) return 4;
      if (acc.switch_group === "low_weekly_warning") return 3;
      if (nextCodexId && acc.id === nextCodexId) return 1;
      return 1;
    };
    const ra = rankOf(a);
    const rb = rankOf(b);
    if (ra !== rb) return ra - rb;
    const wa = typeof a.secondary_resets_at === "number" ? a.secondary_resets_at : Number.POSITIVE_INFINITY;
    const wb = typeof b.secondary_resets_at === "number" ? b.secondary_resets_at : Number.POSITIVE_INFINITY;
    if (wa !== wb) return wa - wb;
    return a.id.localeCompare(b.id);
  });

  const sessionBinding = opts.sessionBinding ?? null;
  const pinnedAccountId =
    sessionBinding?.mode === "pinned" && typeof sessionBinding.pinnedAccountId === "string" && sessionBinding.pinnedAccountId.trim()
      ? sessionBinding.pinnedAccountId.trim()
      : null;
  const canBindSession = Boolean(!isWide && sessionBinding?.canBind);
  const pinnedAccObj = pinnedAccountId ? accounts.find((a) => a.id === pinnedAccountId) || null : null;
  const pinnedAccLabel = pinnedAccObj
    ? (pinnedAccObj.id === "default" && pinnedAccObj.email ? pinnedAccObj.email : pinnedAccObj.email || pinnedAccObj.label || pinnedAccObj.id)
    : pinnedAccountId || "";
  const sessionBroken = Boolean(pinnedAccountId && sessionBinding?.status && sessionBinding.status !== "ready");
  const sessionScopeCardHtml = !isWide && pinnedAccountId
    ? `<section class="agy-auto-card" data-codex-session-scope="sb">
        <div class="agy-auto-head">
          <div class="agy-auto-head-left">
            <span class="agy-auto-title">${escapeHtml(pinnedAccLabel)}</span>
            <span class="agy-pill ${sessionBroken ? "is-err" : "is-accent"}">${escapeHtml(sessionBroken ? t("accSessionUnavailableChip") : t("accSessionPinnedBadge"))}</span>
          </div>
          ${canBindSession ? `<div class="agy-auto-head-right"><button type="button" class="btn btn-subtle rc-mini-btn" data-acc-unpin="sb" ${busy ? "disabled" : ""}>${escapeHtml(t("accUnpinRestoreBtn"))}</button></div>` : ""}
        </div>
        <div class="agy-toggle-desc">${escapeHtml(t("accPinnedNoFailoverHint"))}</div>
      </section>`
    : "";

  let codexStandbySeq = 0;
  const cards = orderedCodexAccounts
    .map((acc) => {
      const isActive = acc.is_active;
      const isSessionPinned = Boolean(pinnedAccountId && acc.id === pinnedAccountId);
      const inFlightCnt = typeof acc.in_flight_turns === "number" ? acc.in_flight_turns : 0;
      const pinnedSessionCnt = typeof acc.pinned_session_count === "number" ? acc.pinned_session_count : 0;
      const autoIncluded = acc.auto_switch_enabled !== false;
      const wRemVal = acc.effective_secondary_remaining ?? acc.secondary_remaining_percent;
      const isCodexUnavail =
        !isActive &&
        (!acc.enabled ||
          !acc.has_auth ||
          acc.switch_group === "unavailable" ||
          (autoIncluded && typeof wRemVal !== "number"));
      const isCodexManualOnly = !isActive && acc.enabled && acc.has_auth && !autoIncluded;
      const codexOrder = !multi || isActive || isCodexUnavail || isCodexManualOnly ? null : ++codexStandbySeq;
      const isCodexNext = !isActive && !isCodexManualOnly && !isCodexUnavail && Boolean(nextCodexId && acc.id === nextCodexId);
      const isCodexAssumedReset =
        !isActive && !isCodexManualOnly && !isCodexUnavail && acc.switch_group === "assumed_reset";
      const isCodexLowWeeklyWarning =
        !isActive && !isCodexManualOnly && !isCodexUnavail && acc.switch_group === "low_weekly_warning";
      const isCodexFallback =
        !isActive &&
        !isCodexManualOnly &&
        !isCodexUnavail &&
        (acc.switch_group === "tail_fallback" ||
          Boolean(fallbackCodexId && acc.id === fallbackCodexId) ||
          (typeof wRemVal === "number" && wRemVal > 0 && wRemVal < 5 && !acc.secondary_estimated_reset));
      const pendingCalibration = !isActive && acc.enabled && acc.has_auth && acc.switch_group === "unavailable";
      const codexRankTone = resolveRankPillTone(acc.switch_group, {
        isExhausted: Boolean(acc.weekly_exhausted),
        isPaused: Boolean(acc.paused),
        isAssumedReset: isCodexAssumedReset,
      });
      const codexOrderPillHtml = !multi || isActive || isCodexManualOnly
        ? ""
        : isCodexUnavail || codexOrder === null
          ? `<span class="agy-pill ${pendingCalibration ? "is-info" : "is-err"} is-rank" title="${escapeHtml(pendingCalibration ? t("agySwitchOrderPendingCalTip") : t("agySwitchOrderUnavailableTip"))}">${escapeHtml(pendingCalibration ? t("agySwitchOrderPendingCal") : t("agySwitchOrderUnavailable"))}</span>`
          : isCodexNext
            ? `<span class="agy-pill is-accent is-rank mono tabular" title="${escapeHtml(t("agySwitchOrderNextTip", { n: codexOrder }))}">${escapeHtml(t("agySwitchOrderNext", { n: codexOrder }))}</span>`
            : isCodexFallback
              ? `<span class="agy-pill is-warn is-rank mono tabular" title="${escapeHtml(t("agySwitchOrderFallbackTip", { n: codexOrder }))}">${escapeHtml(t("agySwitchOrderFallback", { n: codexOrder }))}</span>`
              : isCodexLowWeeklyWarning
                ? `<span class="agy-pill is-warn is-rank mono tabular" title="${escapeHtml(t("agySwitchOrderLowWeeklyTip", { n: codexOrder }))}">${escapeHtml(t("agySwitchOrderRank", { n: codexOrder }))}</span>`
                : `<span class="agy-pill ${codexRankTone} is-rank mono tabular" title="${escapeHtml(t("agySwitchOrderRankTip", { n: codexOrder }))}">${escapeHtml(t("agySwitchOrderRank", { n: codexOrder }))}</span>`;
      const matchedLiveQ = rawLiveQ && liveQuotaAccountId && liveQuotaAccountId === acc.id ? rawLiveQ : null;
      const liveQ =
        matchedLiveQ &&
        (typeof acc.last_checked_at !== "number" ||
          (typeof matchedLiveQ.fetched_at === "number" && matchedLiveQ.fetched_at >= acc.last_checked_at))
          ? matchedLiveQ
          : null;
      const pRem = liveQ?.primary ? liveQ.primary.remaining_percent : acc.primary_remaining_percent;
      const pResets = liveQ?.primary ? liveQ.primary.resets_at : acc.resets_at;
      const sRem = liveQ?.secondary ? liveQ.secondary.remaining_percent : acc.secondary_remaining_percent;
      const sResets = liveQ?.secondary ? liveQ.secondary.resets_at : acc.secondary_resets_at;
      const pEstReset = liveQ?.primary ? false : Boolean(acc.primary_estimated_reset);
      const sEstReset = liveQ?.secondary ? false : Boolean(acc.secondary_estimated_reset);
      const credits = liveQ ? liveQ.reset_credits_available : acc.reset_credits_available;
      const plan = (liveQ?.plan_type ? liveQ.plan_type : acc.plan_type || "").toUpperCase();
      const email = acc.email || "";
      const primaryTitle = formatAccountDisplayName(acc.name, email, acc.id, acc.label);
      const subEmail = email || acc.id;
      const initial = Array.from((primaryTitle || "C").trim())[0]?.toUpperCase() || "C";

      const syncAge = isActive && liveQ?.fetched_at
        ? formatRelativeAge(liveQ.fetched_at) || "0s"
        : acc.last_checked_at
          ? formatRelativeAge(acc.last_checked_at) || "0s"
          : "";
      const syncLabel = isActive
        ? syncAge
          ? t("accActiveJustNow", { time: syncAge })
          : t("agyUpdatedJustNow")
        : syncAge
          ? t("accPassiveHint", { time: syncAge })
          : t("accNeverSynced");

      const pWinLabel = t("agyWin5h");
      const sWinLabel = t("agyWinWeekly");
      const nowSec = Date.now() / 1000;
      const formatProjectedMonthDay = (tsSec: number): string => {
        const d = new Date(tsSec * 1000);
        const pad = (n: number) => String(n).padStart(2, "0");
        return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
      };
      const renderBar = (
        label: string,
        rem: number | null | undefined,
        resets: number | null | undefined,
        estReset: boolean,
        projectedNext?: number | null,
      ): string => {
        const assumed = !isActive && estReset;
        if (assumed) {
          const projFooter =
            typeof projectedNext === "number" && Number.isFinite(projectedNext) && projectedNext > nowSec
              ? `<div class="agy-win-reset">${escapeHtml(t("agyResetProjectedNext", { time: formatProjectedMonthDay(projectedNext) }))}</div>`
              : "";
          return `<div class="agy-win is-assumed-reset">
            <div class="agy-win-top">
              <span class="agy-win-name">${escapeHtml(label)}</span>
              <span class="agy-win-pct is-ok tabular">${escapeHtml(t("agyResetAssumed"))}</span>
            </div>
            ${projFooter}
          </div>`;
        }
        const raw = clampQuotaRaw(rem);
        const tone = raw === null ? "" : resolveQuotaTone(raw).cls;
        return `<div class="agy-win">
          <div class="agy-win-top">
            <span class="agy-win-name">${escapeHtml(label)}</span>
            <span class="agy-win-pct ${tone} tabular">${raw === null ? "—" : `${formatQuotaPct(raw)}%`}</span>
          </div>
          <div class="agy-bar"><div class="agy-bar-fill ${tone}" style="width:${raw === null ? 0 : raw}%"></div></div>
          <div class="agy-win-reset">${escapeHtml(formatCodexResetLine(resets, estReset))}</div>
        </div>`;
      };

      const warmupAccountBadge = (() => {
        if (!savedWarmup.enabled || !warmupTargetSet.has(acc.id)) return "";
        const todayRuns = warmupStatus?.today_by_account?.[acc.id] || [];
        const deferred = warmupStatus?.deferred_by_account?.[acc.id] || null;
        const latestOk = [...todayRuns].reverse().find((r) => r.status === "ok");
        const latestRun = todayRuns[todayRuns.length - 1];
        const slotsText = savedWarmup.times.length <= 2
          ? savedWarmup.times.join("·")
          : `${savedWarmup.times[0]}+${savedWarmup.times.length - 1}`;
        const fullSlotsTip = savedWarmup.times.join(", ");
        const parts: string[] = [];
        if (latestOk) {
          parts.push(`<span class="agy-pill is-ok mono tabular" title="${escapeHtml(fullSlotsTip)}">${escapeHtml(t("codexWarmupBadgeDone", { slot: latestOk.slot }))}</span>`);
        }
        if (
          latestRun &&
          (latestRun.status === "error" || latestRun.status === "rate_limited") &&
          (!latestOk || latestRun !== latestOk)
        ) {
          const errTip = latestRun.error
            ? `${latestRun.slot || ""} · ${latestRun.error}`.trim()
            : fullSlotsTip;
          parts.push(`<span class="agy-pill is-warn" title="${escapeHtml(errTip)}">${escapeHtml(t("codexWarmupBadgeErr"))}</span>`);
        }
        if (deferred && deferred.target_hhmm) {
          const defTip = t("codexWarmupBadgeDeferredTip", {
            slot: deferred.source_slot || "reset",
            time: deferred.target_hhmm,
          });
          parts.push(`<span class="agy-pill is-info mono tabular" title="${escapeHtml(defTip)}">${escapeHtml(t("codexWarmupBadgeDeferred", { time: deferred.target_hhmm }))}</span>`);
        }
        if (!parts.length) {
          parts.push(`<span class="agy-pill is-violet mono tabular" title="${escapeHtml(fullSlotsTip)}">${escapeHtml(t("codexWarmupBadgeScheduled", { slots: slotsText }))}</span>`);
        }
        return parts.join("");
      })();

      const statusPill = acc.paused && !pEstReset
        ? `<span class="agy-pill is-err">${escapeHtml(t("accPausedTag", { reset: formatCompactCountdown(pResets) || "—" }))}</span>`
        : (acc.weekly_exhausted || acc.switch_group === "weekly_exhausted") && !sEstReset
          ? `<span class="agy-pill is-err">${escapeHtml(sWinLabel)} 0%</span>`
          : !acc.has_auth
            ? `<span class="agy-pill is-warn">${escapeHtml(t("accNoAuthTag"))}</span>`
            : isCodexLowWeeklyWarning
              ? `<span class="agy-pill is-warn">${escapeHtml(t("agyLowWeeklyWarningBadge"))}</span>`
              : "";

      const quotaSectionHtml = `<div class="agy-quota-box">
        <div class="agy-pool-label">${escapeHtml(t("codexPoolPrimary"))}</div>
        <div class="agy-win-pair">
          ${renderBar(pWinLabel, pRem, pResets, pEstReset)}
          ${renderBar(sWinLabel, sRem, sResets, sEstReset, acc.projected_weekly_resets_at)}
        </div>
      </div>`;

      return `<article class="agy-card ${isActive || isSessionPinned ? "is-active" : ""}" data-codex-account="${escapeHtml(acc.id)}">
        <div class="agy-card-head">
          <div class="agy-avatar" aria-hidden="true">${escapeHtml(initial)}</div>
          <div class="agy-card-ident">
            <div class="agy-card-name-row">
              <span class="agy-card-name">${escapeHtml(primaryTitle)}</span>
              ${isSessionPinned ? `<span class="agy-pill is-accent">${escapeHtml(t("accSessionPinnedBadge"))}</span>` : ""}
              ${isActive ? `<span class="agy-pill is-ok">${escapeHtml(multi ? t("accGlobalActiveBadge") : t("agyActiveBadge"))}</span>` : codexOrderPillHtml}
              ${plan ? `<span class="agy-pill is-accent">${escapeHtml(plan)}</span>` : ""}
              ${acc.enabled ? `<button type="button" class="agy-queue-tag ${autoIncluded ? "is-on" : "is-manual"}" data-acc-auto-switch="${prefix}" data-acc-id="${escapeHtml(acc.id)}" title="${escapeHtml(autoIncluded ? t("autoQueueTipOn") : t("autoQueueTipOff"))}" ${busy ? "disabled" : ""}>${escapeHtml(autoIncluded ? t("autoQueueBtnOn") : t("autoQueueBtnOff"))}</button>` : ""}
              ${typeof credits === "number" ? `<span class="agy-pill ${credits > 0 ? "is-warn" : "is-info"} tabular">${escapeHtml(t("sbPillCredits", { n: credits }))}</span>` : acc.credits_status === "unknown" && acc.has_auth ? `<span class="agy-pill is-info tabular">${escapeHtml(t("rcStatusUnknownShort"))}</span>` : ""}
              ${warmupAccountBadge}
              ${inFlightCnt > 0 ? `<span class="agy-pill is-info mono tabular">${escapeHtml(t("accInFlightBadge", { n: inFlightCnt }))}</span>` : ""}
              ${pinnedSessionCnt > 0 ? `<span class="agy-pill is-violet mono tabular">${escapeHtml(t("accPinnedSessionsBadge", { n: pinnedSessionCnt }))}</span>` : ""}
              ${statusPill}
            </div>
            <div class="agy-card-email" title="${escapeHtml(subEmail)}">${escapeHtml(subEmail)}</div>
          </div>
        </div>
        ${quotaSectionHtml}
        <div class="agy-card-foot">
          <span class="agy-updated">${escapeHtml(syncLabel)}</span>
          <div class="agy-card-actions">
            ${multi ? `<button type="button" class="btn btn-subtle" data-acc-remove="${prefix}" data-acc-id="${escapeHtml(acc.id)}" ${busy ? "disabled" : ""}>${escapeHtml(t("agyRemoveBtn"))}</button>` : ""}
            <button type="button" class="btn btn-subtle" data-acc-refresh="${prefix}" data-acc-id="${escapeHtml(acc.id)}" ${busy || !acc.has_auth ? "disabled" : ""}>${escapeHtml(t("agyRefreshOne"))}</button>
            ${
              isActive
                ? !isWide && (!pinnedAccountId || pinnedAccountId === acc.id)
                  ? `<button type="button" class="btn btn-subtle codex-quota-jump" data-codex-tab="quota">${escapeHtml(t("accViewQuotaBtn"))}</button>`
                  : ""
                : (() => {
                    const isWeakStandby = Boolean(
                      acc.switch_group === "weekly_exhausted" ||
                        acc.switch_group === "five_hour_limited" ||
                        (acc.weekly_exhausted && !sEstReset) ||
                        (acc.paused && !pEstReset),
                    );
                    const btnCls = isWeakStandby ? "btn btn-subtle" : "btn btn-primary";
                    const btnText = isWeakStandby ? t("agySwitchWeakBtn") : t("accSwitchBtn");
                    return `<button type="button" class="${btnCls}" data-acc-switch="${prefix}" data-acc-id="${escapeHtml(acc.id)}" ${busy || !acc.enabled || !acc.has_auth ? "disabled" : ""}>${escapeHtml(btnText)}</button>`;
                  })()
            }
          </div>
        </div>
      </article>`;
    })
    .join("");

  const pendingLogin = pool?.pending_login;
  const loginActive = Boolean(pendingLogin?.active);
  const loginUrl = pendingLogin?.auth_url || "";
  const loginBannerHtml = loginActive
    ? `<div class="agy-banner is-info" role="status">
        <div class="agy-banner-title" style="display:flex;align-items:center;gap:6px;">
          <span class="acc-spinner" aria-hidden="true"></span>
          <span>${escapeHtml(t("accLoginWaitingTitle"))}</span>
        </div>
        <div class="agy-banner-desc">${escapeHtml(t("accLoginWaitingHint"))}</div>
        <div class="agy-banner-actions">
          ${loginUrl ? `<button type="button" class="btn btn-primary" data-open-url="${escapeHtml(loginUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("accLoginReopenUrl"))}</span></button>` : ""}
          ${loginUrl ? `<button type="button" class="btn btn-subtle" data-acc-copy-url="${escapeHtml(loginUrl)}">${ICONS.copy}<span>${escapeHtml(t("accLoginCopyUrl"))}</span></button>` : ""}
          <button type="button" class="btn btn-subtle" data-acc-login-cancel="${prefix}">${escapeHtml(t("accLoginCancel"))}</button>
        </div>
      </div>`
    : pendingLogin?.status === "failed" && pendingLogin.error
      ? `<div class="agy-banner is-err" role="status"><div class="agy-banner-desc">${escapeHtml(t("accLoginFailedToast", { reason: pendingLogin.error }))}</div></div>`
      : "";

  const listBodyHtml = opts.error
    ? `<div class="agy-banner is-err"><div class="agy-banner-desc">${escapeHtml(t("accLoadErrHint", { reason: opts.error }))}</div></div>`
    : !pool && opts.loading
      ? `<div class="agy-unavail-box"><span class="muted">${escapeHtml(t("accLoadingText"))}</span></div>`
      : cards
        ? `<div class="agy-grid">${cards}</div>`
        : "";

  return `<div class="agy-root ${isWide ? "is-wide" : ""}" data-acc-pool="${prefix}">
    <div class="agy-head">
      <div class="agy-head-left">
        <div class="agy-head-title-row">
          <span class="agy-head-title">${escapeHtml(t("codexAccountsTitle"))}</span>
          ${pool ? `<span class="agy-pill is-ok mono tabular">${escapeHtml(t("sbAccountHealthyCount", { ok: healthy, total }))}</span>` : ""}
        </div>
      </div>
      <div class="agy-card-actions">
        <button type="button" class="btn btn-primary" data-acc-browser-login="${prefix}" ${busy || loginActive ? "disabled" : ""} title="${escapeHtml(t("accAddBrowserTitle"))}"><span>+ ${escapeHtml(t("accAddBtn"))}</span></button>
        <button type="button" class="btn btn-subtle" data-acc-refresh-all="${prefix}" ${busy ? "disabled" : ""}>${ICONS.refresh}<span>${escapeHtml(t("agyRefreshAll"))}</span></button>
      </div>
    </div>
    ${loginBannerHtml}
    ${sessionScopeCardHtml}
    ${autoCardHtml}
    ${warmupCardHtml}
    ${listBodyHtml}
  </div>`;
}

export function isQuotaFailureRecovered(
  rec: TelemetryRecord | null | undefined,
  quota: QuotaPayload | null | undefined,
  thresholdPercent = 5,
): boolean {
  if (!rec || rec.status !== "failed") return false;
  const err = String(rec.error || "");
  if (!/usageLimitExceeded|hit your usage limit|usage limit exceeded|rate limit exceeded|CODEX_QUOTA_PAUSED|CODEX_QUOTA_HANDBACK/i.test(err)) {
    return false;
  }
  if (!quota?.available || quota.ordinary_usage_allowed === false || quota.quota_guard?.paused) {
    return false;
  }
  const rem = quota.primary?.remaining_percent;
  if (typeof rem !== "number" || rem <= thresholdPercent) {
    return false;
  }
  let endMs = NaN;
  if (rec.ended_at) {
    endMs = Date.parse(rec.ended_at);
  } else {
    const startIso = rec.timestamp || rec.started_at || "";
    const startMs = startIso ? Date.parse(startIso) : NaN;
    if (Number.isFinite(startMs)) {
      endMs = startMs + Math.max(0, Number(rec.duration_ms || 0));
    }
  }
  const recTs = Number.isFinite(endMs) ? Math.floor(endMs / 1000) : null;
  if (recTs === null) return true;
  if (typeof quota.fetched_at === "number" && quota.fetched_at >= recTs) return true;
  const ageSec = Date.now() / 1000 - recTs;
  return rem >= 50 && ageSec > 300;
}

export function getExhaustedQuotaWaitUntil(
  quota: QuotaPayload | null | undefined,
  nowSec = Date.now() / 1000,
): number | null {
  if (!quota || !quota.available) return null;
  const secRem = quota.secondary?.remaining_percent;
  const secResets =
    typeof quota.secondary?.resets_at === "number" && Number.isFinite(quota.secondary.resets_at) && quota.secondary.resets_at > 0
      ? quota.secondary.resets_at
      : null;
  const guardResets =
    typeof quota.quota_guard?.resets_at === "number" && Number.isFinite(quota.quota_guard.resets_at) && quota.quota_guard.resets_at > 0
      ? quota.quota_guard.resets_at
      : null;

  if (typeof secRem === "number" && Number.isFinite(secRem) && secRem <= 0) {
    const refResets = secResets ?? (quota.quota_guard?.reason === "weekly_quota_exhausted" ? guardResets : null);
    return refResets !== null && nowSec < refResets ? refResets : null;
  }

  const priRem = quota.primary?.remaining_percent;
  const priResets =
    typeof quota.primary?.resets_at === "number" && Number.isFinite(quota.primary.resets_at) && quota.primary.resets_at > 0
      ? quota.primary.resets_at
      : null;
  if (typeof priRem === "number" && Number.isFinite(priRem) && priRem <= 0) {
    return priResets !== null && nowSec < priResets ? priResets : null;
  }

  if (quota.ordinary_usage_allowed === false) {
    const refResets = guardResets ?? secResets ?? priResets;
    return refResets !== null && nowSec < refResets ? refResets : null;
  }
  return null;
}

export const EXHAUSTED_QUOTA_PROBE_INTERVAL_SEC = 900;

export function getExhaustedQuotaNextProbeAt(
  quota: QuotaPayload | null | undefined,
  nowSec = Date.now() / 1000,
): number | null {
  const waitUntil = getExhaustedQuotaWaitUntil(quota, nowSec);
  if (waitUntil === null) return null;
  if (
    typeof quota?.next_auto_refresh_at === "number" &&
    Number.isFinite(quota.next_auto_refresh_at) &&
    quota.next_auto_refresh_at > 0
  ) {
    return Math.min(waitUntil, quota.next_auto_refresh_at);
  }
  const fetchedAt =
    typeof quota?.fetched_at === "number" && Number.isFinite(quota.fetched_at) && quota.fetched_at > 0
      ? quota.fetched_at
      : null;
  if (fetchedAt === null) return null;
  return Math.min(waitUntil, fetchedAt + EXHAUSTED_QUOTA_PROBE_INTERVAL_SEC);
}

export function shouldAutoRefreshQuota(
  quota: QuotaPayload | null | undefined,
  nowSec = Date.now() / 1000,
): boolean {
  if (!quota || !quota.available) return true;
  const nextProbeAt = getExhaustedQuotaNextProbeAt(quota, nowSec);
  if (nextProbeAt === null) return true;
  return nowSec >= nextProbeAt;
}

export function isQuotaResetPassed(
  quota: QuotaPayload | null | undefined,
  nowSec = Date.now() / 1000,
): boolean {
  if (!quota || !quota.available) return false;
  if (getExhaustedQuotaWaitUntil(quota, nowSec) !== null) return false;
  const fetchedAt = typeof quota.fetched_at === "number" && Number.isFinite(quota.fetched_at) ? quota.fetched_at : null;
  const windows = [quota.primary?.resets_at, quota.secondary?.resets_at, quota.quota_guard?.paused ? quota.quota_guard.resets_at : null];
  for (const resetsAt of windows) {
    if (typeof resetsAt === "number" && Number.isFinite(resetsAt) && resetsAt > 0 && nowSec >= resetsAt) {
      if (fetchedAt === null || fetchedAt <= resetsAt) {
        return true;
      }
    }
  }
  return false;
}

export function formatRelativeAge(tsSec?: number | null): string {
  if (!tsSec || !Number.isFinite(tsSec)) return "";
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - tsSec));
  if (diff < 60) return `${diff}s`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h`;
  return `${Math.floor(diff / 86400)}d`;
}

export function formatShortDateTime(tsSec?: number | null): string {
  if (!tsSec || !Number.isFinite(tsSec)) return "";
  const d = new Date(tsSec * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function formatCompactMonthDayTime(tsSec: number | null | undefined): string {
  if (!tsSec || !Number.isFinite(tsSec)) return "";
  const d = new Date(tsSec * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function formatCountdownShort(targetTsSec: number | null | undefined): string {
  if (!targetTsSec || !Number.isFinite(targetTsSec)) return "";
  const diffSec = Math.max(0, Math.round(targetTsSec - Date.now() / 1000));
  const lang = getLang();
  const totalMins = Math.max(1, Math.round(diffSec / 60));
  if (totalMins < 60) return lang === "zh" ? `${totalMins}分钟` : `${totalMins}m`;
  const hours = Math.floor(totalMins / 60);
  const mins = totalMins % 60;
  if (hours < 24) {
    if (mins === 0) return lang === "zh" ? `${hours}小时` : `${hours}h`;
    return lang === "zh" ? `${hours}小时 ${mins}分` : `${hours}h ${mins}m`;
  }
  const days = Math.floor(hours / 24);
  const remHours = hours % 24;
  if (remHours === 0) return lang === "zh" ? `${days}天` : `${days}d`;
  return lang === "zh" ? `${days}天 ${remHours}小时` : `${days}d ${remHours}h`;
}

export function formatResetCreditExpiry(
  cards: ResetCreditItem[] | null | undefined,
): { label: string; shortLabel: string; fullTitle: string; sbTone: string; dashTone: string } | null {
  const avail = (cards || []).filter(
    (c) => (c.status === "available" || c.status === "unknown") && typeof c.expires_at === "number" && Number.isFinite(c.expires_at) && c.expires_at > 0,
  );
  if (!avail.length) return null;
  avail.sort((a, b) => Number(a.expires_at) - Number(b.expires_at));
  const ts = Number(avail[0].expires_at);
  const at = formatCompactMonthDayTime(ts);
  const fullTitle = formatShortDateTime(ts);
  const diffSec = ts - Date.now() / 1000;
  if (diffSec <= 0) {
    return {
      label: t("quotaCreditExpired", { at }),
      shortLabel: t("quotaCreditExpired", { at }),
      fullTitle,
      sbTone: "is-err",
      dashTone: "pill-err",
    };
  }
  const eta = formatCountdownShort(ts);
  const sbTone = diffSec <= 48 * 3600 ? "is-err" : diffSec <= 7 * 86400 ? "is-warn" : "is-mode-manual";
  const dashTone = diffSec <= 48 * 3600 ? "pill-err" : diffSec <= 7 * 86400 ? "pill-run" : "pill-info";
  return {
    label: t("quotaCreditExpires", { at, eta }),
    shortLabel: t("quotaCreditExpiresShort", { at }),
    fullTitle,
    sbTone,
    dashTone,
  };
}

export function renderTiboLastResetBadge(tibo: TiboMonitorPayload | null | undefined): string {
  const officialAt =
    tibo?.last_official_reset?.reset_at ??
    tibo?.last_official_reset?.published_at ??
    (tibo?.last_reset_source === "official_post" ? tibo?.last_reset_at : null);
  const inferredAt =
    tibo?.last_inferred_reset?.detected_at ??
    tibo?.inferred_reset?.detected_at ??
    (tibo?.last_reset_source === "inferred_quota" ? tibo?.last_reset_at : null);
  let latestTs: number | null = null;
  let source: "official" | "silent" | null = null;
  if (typeof officialAt === "number" && Number.isFinite(officialAt) && officialAt > 0) {
    latestTs = officialAt;
    source = "official";
  }
  if (typeof inferredAt === "number" && Number.isFinite(inferredAt) && inferredAt > (latestTs ?? 0)) {
    latestTs = inferredAt;
    source = "silent";
  }
  if (!latestTs && typeof tibo?.last_reset_at === "number" && Number.isFinite(tibo.last_reset_at) && tibo.last_reset_at > 0) {
    latestTs = tibo.last_reset_at;
    source = tibo.last_reset_source === "inferred_quota" ? "silent" : "official";
  }
  if (!latestTs) {
    return `<span class="pill mono">${escapeHtml(t("tiboLastResetNoneChip"))}</span>`;
  }
  const dt = formatCompactMonthDayTime(latestTs);
  const age = formatRelativeAge(latestTs) || "0s";
  const isEstimated =
    source === "official" &&
    Boolean(
      tibo?.last_official_reset?.scheduled_at &&
      tibo?.last_official_reset?.reset_at === tibo?.last_official_reset?.scheduled_at,
    );
  const tip =
    source === "silent"
      ? t("tiboLastResetSilentTip")
      : isEstimated
        ? t("tiboLastResetEstimatedTip")
        : t("tiboLastResetOfficialTip");
  return `<span class="pill pill-info mono tabular" tabindex="0" data-tip="${escapeHtml(tip)}">${escapeHtml(t("tiboLastResetChip", { time: dt, age }))}</span>`;
}

export function formatTiboMatchExcerpt(
  text: string | null | undefined,
  cues?: string[] | string | null,
  maxLen = 140,
): string {
  const clean = String(text || "").replace(/\s+/g, " ").trim();
  if (!clean || clean.length <= maxLen) return clean;
  const cueList = Array.isArray(cues) ? cues : typeof cues === "string" && cues ? [cues] : [];
  const lower = clean.toLowerCase();
  let matchIdx = -1;
  let matchLen = 0;
  for (const rawCue of cueList) {
    const cue = String(rawCue || "").trim().toLowerCase();
    if (!cue) continue;
    const idx = lower.indexOf(cue);
    if (idx !== -1 && (matchIdx === -1 || cue.length > matchLen)) {
      matchIdx = idx;
      matchLen = cue.length;
    }
  }
  if (matchIdx === -1) {
    const fallback = /\breset(?:\s+button|s|ting)?\b/i.exec(clean);
    if (fallback) {
      matchIdx = fallback.index;
      matchLen = fallback[0].length;
    }
  }
  if (matchIdx === -1) {
    return `${clean.slice(0, maxLen - 1).trimEnd()}…`;
  }
  const center = matchIdx + Math.floor(matchLen / 2);
  let start = Math.max(0, center - Math.floor(maxLen / 2));
  let end = Math.min(clean.length, start + maxLen);
  if (end === clean.length) {
    start = Math.max(0, end - maxLen);
  }
  if (start > 0) {
    const nextSpace = clean.indexOf(" ", start);
    if (nextSpace !== -1 && nextSpace < matchIdx && nextSpace - start <= 18) {
      start = nextSpace + 1;
    }
  }
  if (end < clean.length) {
    const prevSpace = clean.lastIndexOf(" ", end);
    if (prevSpace > matchIdx + matchLen && end - prevSpace <= 18) {
      end = prevSpace;
    }
  }
  const prefix = start > 0 ? "…" : "";
  const suffix = end < clean.length ? "…" : "";
  return `${prefix}${clean.slice(start, end).trim()}${suffix}`;
}

export function formatTiboAccountSummary(inferred: {
  account_id?: string | null;
  account_label?: string | null;
  account_count?: number;
  corroborated_accounts?: TiboCorroboratedAccount[];
  accounts?: TiboCorroboratedAccount[];
}): string {
  const base = inferred.account_label || inferred.account_id || "default";
  const count =
    typeof inferred.account_count === "number" && inferred.account_count > 1
      ? inferred.account_count
      : Array.isArray(inferred.corroborated_accounts) && inferred.corroborated_accounts.length > 1
        ? inferred.corroborated_accounts.length
        : Array.isArray(inferred.accounts) && inferred.accounts.length > 1
          ? inferred.accounts.length
          : 1;
  if (count > 1) {
    return t("tiboAccountMultiLabel", { account: base, count });
  }
  return base;
}

export function formatResetIntervalShort(hours: number | null | undefined): string {
  if (typeof hours !== "number" || !Number.isFinite(hours) || hours < 0) return "";
  if (hours < 1) {
    return `${Math.max(1, Math.round(hours * 60))}m`;
  }
  if (hours < 48) {
    const val = Math.round(hours * 10) / 10;
    return `${Number.isInteger(val) ? val.toFixed(0) : val.toFixed(1)}h`;
  }
  const days = Math.round((hours / 24) * 10) / 10;
  return `${Number.isInteger(days) ? days.toFixed(0) : days.toFixed(1)}d`;
}

function formatTiboWindowCaption(startAt?: number | null, endAt?: number | null): string {
  if (
    typeof startAt !== "number" ||
    !Number.isFinite(startAt) ||
    startAt <= 0 ||
    typeof endAt !== "number" ||
    !Number.isFinite(endAt) ||
    endAt <= startAt
  ) {
    return "";
  }
  if (endAt - startAt > 24 * 3600) return "";
  return t("tiboDetectedWindowHint", {
    start: formatCompactMonthDayTime(startAt),
    end: formatCompactMonthDayTime(endAt),
  });
}

function formatTimelineAxisTick(ts: number): { date: string; time: string } {
  const full = formatCompactMonthDayTime(ts);
  const parts = full.split(" ");
  if (parts.length >= 2) {
    return { date: parts[0], time: parts.slice(1).join(" ") };
  }
  return { date: full, time: "" };
}

function getCanonicalRecentResets(tibo: TiboMonitorPayload | null | undefined): TiboResetTimelineItem[] {
  if (Array.isArray(tibo?.recent_resets) && tibo.recent_resets.length > 0) {
    return tibo.recent_resets
      .filter((item) => item && typeof item.reset_at === "number" && Number.isFinite(item.reset_at) && item.reset_at > 0)
      .slice(0, 10);
  }
  // Backward-compatible fallback for older backend snapshots without recent_resets.
  const fallback: TiboResetTimelineItem[] = [];
  const off = tibo?.last_official_reset;
  const offAt = off?.reset_at ?? off?.published_at ?? null;
  if (typeof offAt === "number" && Number.isFinite(offAt) && offAt > 0) {
    fallback.push({
      id: off?.id || `official:${offAt}`,
      source: "official_post",
      reset_at: offAt,
      reset_iso: off?.reset_iso || null,
      is_estimated_deadline: Boolean(off?.scheduled_at && off?.reset_at === off?.scheduled_at),
      label: off?.text || null,
      url: off?.url || null,
      detection_basis: "official_post",
    });
  }
  const inf = tibo?.last_inferred_reset || tibo?.inferred_reset;
  if (inf && typeof inf.detected_at === "number" && Number.isFinite(inf.detected_at) && inf.detected_at > 0) {
    fallback.push({
      id: inf.id,
      source: "inferred_quota",
      reset_at: inf.detected_at,
      reset_iso: inf.detected_iso || null,
      window_start_at: inf.window_start_at ?? null,
      window_end_at: inf.latest_detected_at ?? null,
      time_precision: "detected_window",
      label: inf.account_label || inf.account_id,
      account_id: inf.account_id,
      account_label: inf.account_label,
      account_count: inf.account_count ?? 1,
      accounts: inf.corroborated_accounts,
      detection_basis: inf.detection_basis || "quota_refill",
      prev_weekly_remaining_percent: inf.prev_weekly_remaining_percent,
      curr_weekly_remaining_percent: inf.curr_weekly_remaining_percent,
      hours_before_normal_reset: inf.hours_before_normal_reset,
      shifted_hours: inf.shifted_hours,
    });
  }
  fallback.sort((a, b) => a.reset_at - b.reset_at);
  for (let i = 1; i < fallback.length; i += 1) {
    fallback[i].interval_hours_from_prev = Math.round(((fallback[i].reset_at - fallback[i - 1].reset_at) / 3600) * 10) / 10;
  }
  return fallback.reverse();
}

export function renderTiboResetTimelineStrip(
  tibo: TiboMonitorPayload | null | undefined,
  opts?: { compact?: boolean; maxNodes?: number },
): string {
  if (!tibo?.enabled) return "";
  const compact = Boolean(opts?.compact);
  const maxNodes = opts?.maxNodes ?? (compact ? 5 : 6);
  const newestFirst = getCanonicalRecentResets(tibo);
  const plan = tibo.active_plan;
  const nowSec = Math.floor(Date.now() / 1000);
  const upcomingPlanAt =
    plan?.scheduled_at && Number.isFinite(plan.scheduled_at) && plan.scheduled_at > nowSec
      ? plan.scheduled_at
      : null;

  if (newestFirst.length === 0 && !upcomingPlanAt) {
    if (compact) return "";
    return `<div class="tibo-tl-empty">${escapeHtml(t("tiboTimelineEmpty"))}</div>`;
  }

  const chrono = newestFirst.slice(0, maxNodes).reverse();
  const hasOfficial = chrono.some((item) => item.source === "official_post");
  const hasSilent = chrono.some((item) => item.source !== "official_post");

  type AxisNode = {
    kind: "official" | "estimated" | "silent" | "now" | "plan";
    ts: number;
    pos: number;
    dateLabel: string;
    timeLabel: string;
    title: string;
    intervalHours?: number | null;
    isHistorical: boolean;
  };

  const nodes: AxisNode[] = chrono.map((item, idx) => {
    const isOfficial = item.source === "official_post";
    const kind: AxisNode["kind"] = isOfficial
      ? item.is_estimated_deadline
        ? "estimated"
        : "official"
      : "silent";
    const tick = formatTimelineAxisTick(item.reset_at);
    const sourceText =
      kind === "official"
        ? t("tiboTimelineSourceOfficial")
        : kind === "estimated"
          ? t("tiboTimelineSourceEstimated")
          : t("tiboTimelineSourceSilent");
    const age = formatRelativeAge(item.reset_at) || "0s";
    const gapText =
      idx > 0 && typeof item.interval_hours_from_prev === "number"
        ? ` · ${t("tiboTimelineIntervalPrev", { gap: formatResetIntervalShort(item.interval_hours_from_prev) })}`
        : "";
    const detail = isOfficial
      ? formatTiboMatchExcerpt(item.label, undefined, 110)
      : `${formatTiboAccountSummary(item)}${
          typeof item.prev_weekly_remaining_percent === "number" &&
          typeof item.curr_weekly_remaining_percent === "number"
            ? ` (${item.prev_weekly_remaining_percent}% → ${item.curr_weekly_remaining_percent}%)`
            : ""
        }`;
    const winHint = !isOfficial ? formatTiboWindowCaption(item.window_start_at, item.reset_at) : "";
    const titleParts = [
      `${sourceText} · ${formatShortDateTime(item.reset_at)} (${age})${gapText}`,
      detail,
      winHint,
    ].filter(Boolean);
    return {
      kind,
      ts: item.reset_at,
      pos: 0,
      dateLabel: tick.date,
      timeLabel: tick.time,
      title: titleParts.join("\n"),
      intervalHours: idx > 0 ? item.interval_hours_from_prev : null,
      isHistorical: true,
    };
  });

  if (upcomingPlanAt) {
    const tick = formatTimelineAxisTick(upcomingPlanAt);
    const eta = formatCountdownShort(upcomingPlanAt);
    nodes.push({
      kind: "plan",
      ts: upcomingPlanAt,
      pos: 0,
      dateLabel: tick.date,
      timeLabel: tick.time,
      title: `${t("tiboTimelineLegendPlan")} · ${formatShortDateTime(upcomingPlanAt)} (${eta})`,
      isHistorical: false,
    });
  } else {
    nodes.push({
      kind: "now",
      ts: nowSec,
      pos: 0,
      dateLabel: t("tiboTimelineNow"),
      timeLabel: "",
      title: `${t("tiboTimelineNow")} · ${formatShortDateTime(nowSec)}`,
      isHistorical: false,
    });
  }

  // Compute proportional horizontal positions within [7%, 93%] with non-colliding minimum gap.
  const minX = 7;
  const maxX = 93;
  const count = nodes.length;
  if (count === 1) {
    nodes[0].pos = 50;
  } else {
    const firstTs = nodes[0].ts;
    const lastTs = nodes[count - 1].ts;
    const span = lastTs - firstTs;
    const minGap = Math.min(18, (maxX - minX) / Math.max(count - 1, 1) * 0.72);
    for (let i = 0; i < count; i += 1) {
      if (span <= 0) {
        nodes[i].pos = minX + ((maxX - minX) * i) / (count - 1);
      } else {
        nodes[i].pos = minX + ((nodes[i].ts - firstTs) / span) * (maxX - minX);
      }
    }
    // Forward pass: enforce minimum separation.
    for (let i = 1; i < count; i += 1) {
      if (nodes[i].pos - nodes[i - 1].pos < minGap) {
        nodes[i].pos = nodes[i - 1].pos + minGap;
      }
    }
    // Backward pass: keep within maxX while preserving minGap.
    if (nodes[count - 1].pos > maxX) {
      nodes[count - 1].pos = maxX;
      for (let i = count - 2; i >= 0; i -= 1) {
        if (nodes[i + 1].pos - nodes[i].pos < minGap) {
          nodes[i].pos = nodes[i + 1].pos - minGap;
        }
      }
      if (nodes[0].pos < minX) {
        for (let i = 0; i < count; i += 1) {
          nodes[i].pos = minX + ((maxX - minX) * i) / (count - 1);
        }
      }
    }
  }

  const segmentsHtml: string[] = [];
  for (let i = 1; i < count; i += 1) {
    const prev = nodes[i - 1];
    const curr = nodes[i];
    const left = prev.pos;
    const width = Math.max(0, curr.pos - prev.pos);
    const isTrailing = !curr.isHistorical;
    let gapLabel = "";
    if (width >= 15) {
      if (curr.isHistorical && typeof curr.intervalHours === "number" && Number.isFinite(curr.intervalHours) && curr.intervalHours >= 0) {
        gapLabel = formatResetIntervalShort(curr.intervalHours);
      } else if (isTrailing && curr.ts > prev.ts) {
        gapLabel = formatResetIntervalShort((curr.ts - prev.ts) / 3600);
      }
    }
    segmentsHtml.push(
      `<div class="tibo-tl-seg ${isTrailing ? "is-trailing" : ""}" style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%;">` +
        `<span class="tibo-tl-line"></span>` +
        (gapLabel ? `<span class="tibo-tl-gap mono tabular">${escapeHtml(gapLabel)}</span>` : "") +
      `</div>`,
    );
  }

  const nodesHtml = nodes
    .map(
      (node) => `<button type="button" class="tibo-tl-node is-${node.kind}" style="left:${node.pos.toFixed(2)}%;" data-tip="${escapeHtml(node.title)}" aria-label="${escapeHtml(node.title)}" aria-expanded="false">
        <span class="tibo-tl-dot" aria-hidden="true"></span>
        <span class="tibo-tl-tick mono tabular">
          <span class="tibo-tl-date">${escapeHtml(node.dateLabel)}</span>
          ${node.timeLabel ? `<span class="tibo-tl-time">${escapeHtml(node.timeLabel)}</span>` : ""}
        </span>
      </button>`,
    )
    .join("");

  const legendItems: string[] = [];
  if (hasOfficial) {
    legendItems.push(`<span class="tibo-tl-leg"><i class="tibo-tl-dot is-official"></i>${escapeHtml(t("tiboTimelineLegendOfficial"))}</span>`);
  }
  if (hasSilent) {
    legendItems.push(`<span class="tibo-tl-leg"><i class="tibo-tl-dot is-silent"></i>${escapeHtml(t("tiboTimelineLegendSilent"))}</span>`);
  }
  if (upcomingPlanAt) {
    legendItems.push(`<span class="tibo-tl-leg"><i class="tibo-tl-dot is-plan"></i>${escapeHtml(t("tiboTimelineLegendPlan"))}</span>`);
  }

  return `<div class="tibo-tl-strip ${compact ? "is-compact" : ""}">
    <div class="tibo-tl-head">
      <div class="tibo-tl-head-l">
        <span class="tibo-tl-title">${escapeHtml(t("tiboTimelineTitle"))}</span>
        ${newestFirst.length > 0 ? `<span class="tibo-tl-count mono tabular">${escapeHtml(t("tiboTimelineCount", { n: newestFirst.length }))}</span>` : ""}
      </div>
      ${legendItems.length ? `<div class="tibo-tl-legend">${legendItems.join("")}</div>` : ""}
    </div>
    <div class="tibo-tl-track" role="group" aria-label="${escapeHtml(t("tiboTimelineTitle"))}">
      ${segmentsHtml.join("")}
      ${nodesHtml}
    </div>
  </div>`;
}

function renderTiboRecentHistorySection(tibo: TiboMonitorPayload | null | undefined): string {
  const recent = getCanonicalRecentResets(tibo).slice(0, 6);
  if (recent.length === 0) {
    return "";
  }
  const hasSilent = recent.some((item) => item.source !== "official_post");
  const rowsHtml = recent
    .map((item) => {
      const isOfficial = item.source === "official_post";
      const badgeCls = isOfficial
        ? item.is_estimated_deadline
          ? "tibo-hist-tag is-estimated"
          : "tibo-hist-tag is-official"
        : "tibo-hist-tag is-silent";
      const badgeText = isOfficial
        ? item.is_estimated_deadline
          ? t("tiboTimelineSourceEstimated")
          : t("tiboTimelineSourceOfficial")
        : t("tiboTimelineSourceSilent");
      const age = formatRelativeAge(item.reset_at) || "0s";
      const gapBadge =
        typeof item.interval_hours_from_prev === "number" && Number.isFinite(item.interval_hours_from_prev)
          ? `<span class="tibo-hist-gap mono tabular">${escapeHtml(t("tiboTimelineIntervalPrev", { gap: formatResetIntervalShort(item.interval_hours_from_prev) }))}</span>`
          : "";
      const safeUrl = isOfficial ? sanitizeTiboExternalUrl(item.url) : null;
      let detailText = "";
      if (isOfficial) {
        detailText = formatTiboMatchExcerpt(item.label, undefined, 130);
      } else {
        const accSummary = formatTiboAccountSummary(item);
        const pct =
          typeof item.prev_weekly_remaining_percent === "number" &&
          typeof item.curr_weekly_remaining_percent === "number"
            ? ` · ${item.prev_weekly_remaining_percent}% → ${item.curr_weekly_remaining_percent}%`
            : "";
        const winHint = formatTiboWindowCaption(item.window_start_at, item.reset_at);
        detailText = `${accSummary}${pct}${winHint ? ` · ${winHint}` : ""}`;
      }
      return `<li class="tibo-hist-item">
        <div class="tibo-hist-top">
          <span class="${badgeCls}">${escapeHtml(badgeText)}</span>
          <span class="tibo-hist-time mono tabular">${escapeHtml(formatShortDateTime(item.reset_at))}</span>
          <span class="tibo-hist-age mono tabular">${escapeHtml(age)}</span>
          ${gapBadge}
        </div>
        <div class="tibo-hist-sub">
          <span>${escapeHtml(detailText)}</span>
          ${
            safeUrl
              ? ` <button type="button" class="tibo-link-btn" data-open-url="${escapeHtml(safeUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboOpenPost"))}</span></button>`
              : ""
          }
        </div>
      </li>`;
    })
    .join("");

  return `<div class="tibo-insight-stat tibo-insight-history">
    <div class="tibo-adv-head">
      <span class="tibo-insight-k">${escapeHtml(t("tiboTimelineTitle"))}</span>
      <span class="tibo-tl-count mono tabular">${escapeHtml(t("tiboTimelineCount", { n: recent.length }))}</span>
    </div>
    <ol class="tibo-hist-list">${rowsHtml}</ol>
    ${hasSilent ? `<span class="tibo-insight-sub">${escapeHtml(t("tiboTimelineFootNote"))}</span>` : ""}
  </div>`;
}

function inferredShiftedHours(inferred: TiboInferredReset): number {
  if (typeof inferred.shifted_hours === "number" && Number.isFinite(inferred.shifted_hours)) {
    return inferred.shifted_hours;
  }
  if (
    typeof inferred.curr_weekly_resets_at === "number" &&
    typeof inferred.prev_weekly_resets_at === "number"
  ) {
    return Math.round(((inferred.curr_weekly_resets_at - inferred.prev_weekly_resets_at) / 3600) * 10) / 10;
  }
  return inferred.hours_before_normal_reset;
}

export function formatTiboInferredDetail(
  inferred: TiboInferredReset,
  variant: "alert" | "card" = "alert",
): string {
  const account = formatTiboAccountSummary(inferred);
  const isCycleShift = inferred.detection_basis === "cycle_shift_only";
  const winHint = formatTiboWindowCaption(inferred.window_start_at, inferred.detected_at);
  let base: string;
  if (isCycleShift) {
    const shift = inferredShiftedHours(inferred);
    const pctChanged = inferred.prev_weekly_remaining_percent !== inferred.curr_weekly_remaining_percent;
    if (pctChanged) {
      base = variant === "card"
        ? t("tiboSilentLastResetDetailCycleShiftChanged", {
            account,
            hours: inferred.hours_before_normal_reset,
            prev: inferred.prev_weekly_remaining_percent,
            curr: inferred.curr_weekly_remaining_percent,
            shift,
          })
        : t("tiboInferredDetailCycleShiftChanged", {
            hours: inferred.hours_before_normal_reset,
            prev: inferred.prev_weekly_remaining_percent,
            curr: inferred.curr_weekly_remaining_percent,
            shift,
          });
    } else {
      base = variant === "card"
        ? t("tiboSilentLastResetDetailCycleShift", {
            account,
            hours: inferred.hours_before_normal_reset,
            curr: inferred.curr_weekly_remaining_percent,
            shift,
          })
        : t("tiboInferredDetailCycleShift", {
            hours: inferred.hours_before_normal_reset,
            curr: inferred.curr_weekly_remaining_percent,
            shift,
          });
    }
  } else {
    base = variant === "card"
      ? t("tiboSilentLastResetDetail", {
          account,
          hours: inferred.hours_before_normal_reset,
          prev: inferred.prev_weekly_remaining_percent,
          curr: inferred.curr_weekly_remaining_percent,
        })
      : t("tiboInferredDetail", {
          hours: inferred.hours_before_normal_reset,
          prev: inferred.prev_weekly_remaining_percent,
          curr: inferred.curr_weekly_remaining_percent,
        });
  }
  return winHint ? `${base} ${winHint}` : base;
}

export function formatTiboInferredTip(inferred: TiboInferredReset): string {
  const account = formatTiboAccountSummary(inferred);
  if (inferred.detection_basis === "cycle_shift_only") {
    const shift = inferredShiftedHours(inferred);
    if (inferred.prev_weekly_remaining_percent !== inferred.curr_weekly_remaining_percent) {
      return t("tiboSaysInferredTipCycleShiftChanged", {
        account,
        prev: inferred.prev_weekly_remaining_percent,
        curr: inferred.curr_weekly_remaining_percent,
        shift,
      });
    }
    return t("tiboSaysInferredTipCycleShift", {
      account,
      curr: inferred.curr_weekly_remaining_percent,
      shift,
    });
  }
  return t("tiboSaysInferredTip", {
    account,
    prev: inferred.prev_weekly_remaining_percent,
    curr: inferred.curr_weekly_remaining_percent,
  });
}

export function renderTiboSaysBadge(tibo: TiboMonitorPayload | null | undefined): string {
  const plan = tibo?.active_plan;
  const inferred = tibo?.inferred_reset;
  const unconfirmed = tibo?.unconfirmed_plan;
  const tease = tibo?.tease_signal;
  const status = tibo?.plan_status || tibo?.tibo_says || (tibo?.ok ? "quiet" : "offline");
  const isScheduled = Boolean(plan?.scheduled_at && plan.scheduled_at > Date.now() / 1000);
  const isInferred = !isScheduled && Boolean(inferred);
  const isUnconfirmed = !isScheduled && !isInferred && Boolean(unconfirmed || status === "unconfirmed");
  const isTeased = !isScheduled && !isInferred && !isUnconfirmed && Boolean(tease || status === "teased");
  const isQuiet = !isScheduled && !isInferred && !isUnconfirmed && !isTeased && (status === "quiet" || Boolean(tibo?.ok));

  let label = t("tiboSaysOffline");
  let tip = t("tiboSaysOfflineTip");
  let url = tibo?.profile_url || "https://x.com/thsottiaux";
  let cls = "tibo-says-pill";
  let liveDot = false;

  if (isScheduled && plan?.scheduled_at) {
    const timeStr = formatCompactMonthDayTime(plan.scheduled_at);
    label = plan.time_precision === "approximate"
      ? t("tiboSaysScheduledApprox", { time: timeStr })
      : t("tiboSaysScheduled", { time: timeStr });
    tip = t("tiboSaysScheduledTip");
    url = plan.url || url;
    cls = "tibo-says-pill is-live";
    liveDot = true;
  } else if (isInferred && inferred) {
    label = t("tiboSaysInferred");
    tip = formatTiboInferredTip(inferred);
    cls = "tibo-says-pill is-live";
    liveDot = true;
  } else if (isUnconfirmed) {
    label = t("tiboSaysUnconfirmed");
    tip = t("tiboSaysUnconfirmedTip");
    url = unconfirmed?.url || url;
    cls = "tibo-says-pill is-signal";
    liveDot = true;
  } else if (isTeased) {
    label = t("tiboSaysTeased");
    tip = t("tiboSaysTeasedTip");
    url = tease?.url || url;
    cls = "tibo-says-pill is-signal";
    liveDot = true;
  } else if (isQuiet) {
    label = t("tiboSaysQuiet");
    tip = t("tiboSaysQuietTip");
    cls = "tibo-says-pill is-quiet";
  }

  const safeUrl = sanitizeTiboExternalUrl(url) || "https://x.com/thsottiaux";
  return `<button type="button" class="${cls}" data-open-url="${escapeHtml(safeUrl)}" title="${escapeHtml(tip)}">
    ${ICONS.tiboSays}
    <span>${escapeHtml(label)}</span>
    ${liveDot ? `<span class="tibo-says-dot" aria-hidden="true"></span>` : ""}
  </button>`;
}

export function sanitizeTiboExternalUrl(raw: string | null | undefined): string | null {
  const value = String(raw || "").trim();
  if (!value) return null;
  try {
    const parsed = new URL(value);
    if (parsed.protocol !== "https:") return null;
    const host = parsed.hostname.toLowerCase();
    if (
      host === "x.com" ||
      host === "www.x.com" ||
      host === "twitter.com" ||
      host === "www.twitter.com" ||
      host === "bsky.app" ||
      host === "status.openai.com"
    ) {
      return parsed.toString();
    }
  } catch {
    return null;
  }
  return null;
}

export interface TiboSyncCoordinator {
  isChecking(): boolean;
  fetchStatus(force?: boolean): Promise<void>;
  dismiss(postId: string): Promise<void>;
}

export function createTiboSyncCoordinator(hooks: {
  callStatus: (force: boolean) => Promise<TiboMonitorPayload | null>;
  callDismiss: (postId: string) => Promise<TiboMonitorPayload | null>;
  onData: (data: TiboMonitorPayload, source: "status" | "dismiss") => void;
  onStatusStateChange?: (checking: boolean) => void;
  onDismissError?: () => void;
  onDismissSettled?: () => void;
}): TiboSyncCoordinator {
  let reqSeq = 0;
  let checking = false;
  let dismissInFlight = 0;
  let pendingRefresh = false;
  let pendingForce = false;
  let needsConvergenceRefresh = false;

  const scheduleConvergenceIfIdle = (): void => {
    if ((pendingRefresh || needsConvergenceRefresh) && !checking && dismissInFlight === 0) {
      const nextForce = pendingForce;
      pendingRefresh = false;
      pendingForce = false;
      needsConvergenceRefresh = false;
      void fetchStatus(nextForce);
    }
  };

  const fetchStatus = async (force = false): Promise<void> => {
    if (checking || dismissInFlight > 0) {
      pendingRefresh = true;
      pendingForce = pendingForce || force;
      return;
    }
    const seq = ++reqSeq;
    checking = true;
    hooks.onStatusStateChange?.(true);
    try {
      const data = await hooks.callStatus(force);
      if (data && seq === reqSeq) {
        hooks.onData(data, "status");
      }
    } catch {
      // Ignore transient monitor failures.
    } finally {
      checking = false;
      hooks.onStatusStateChange?.(false);
      scheduleConvergenceIfIdle();
    }
  };

  const dismiss = async (postId: string): Promise<void> => {
    const seq = ++reqSeq;
    dismissInFlight += 1;
    // Any overlap with an in-flight status fetch OR another dismiss can discard a newer server snapshot;
    // always queue a final converging read once all overlapping operations settle.
    if (dismissInFlight > 1 || checking) {
      needsConvergenceRefresh = true;
      pendingRefresh = true;
    }
    try {
      const data = await hooks.callDismiss(postId);
      if (data && seq === reqSeq) {
        hooks.onData(data, "dismiss");
      }
      hooks.onDismissSettled?.();
    } catch {
      hooks.onDismissError?.();
    } finally {
      dismissInFlight = Math.max(0, dismissInFlight - 1);
      scheduleConvergenceIfIdle();
    }
  };

  return {
    isChecking: () => checking,
    fetchStatus,
    dismiss,
  };
}

export function renderTiboInsightsCard(tibo: TiboMonitorPayload | null | undefined): string {
  const lang = getLang();
  const explain =
    lang === "zh"
      ? tibo?.reset_explanation_zh ||
        "重置提醒分为三部分：① Tibo (@thsottiaux) 官方发文公告的重置计划、疑似信号与重置记录；② 未公告且未按一周（7 天）周期提前发生的静默重置（按账号周额度突变自动推断）；③ 综合 @thsottiaux 动态与 OpenAI Status 故障上下文的多源信号研判。本提醒仅告知重置动态，不是真实重置卡，不会发放或消耗重置额度。"
      : tibo?.reset_explanation_en ||
        "Reset reminders have three parts: (1) official @thsottiaux announcements, soft reset signals & recent resets, (2) unannounced off-cycle silent resets detected when weekly quota refills before its 7-day cycle ends, and (3) a multi-signal advisory combining @thsottiaux posts with OpenAI Status incidents. Reminder only — not a real reset card.";

  // Part 1: Official @thsottiaux announcement (upcoming schedule + recent official reset history)
  const plan = tibo?.active_plan;
  const unconfirmed = tibo?.unconfirmed_plan;
  const tease = tibo?.tease_signal;
  let planVal = t("tiboNoPlanYet");
  let planSub = "";
  let planUrl: string | null = null;
  if (plan?.scheduled_at && plan.scheduled_at > Date.now() / 1000) {
    const dtStr = formatShortDateTime(plan.scheduled_at);
    const eta = formatCountdownShort(plan.scheduled_at);
    planVal = plan.time_precision === "approximate"
      ? t("tiboAlertTimeApprox", { time: dtStr, eta })
      : t("tiboAlertTimeExact", { time: dtStr, eta });
    planSub = t("tiboAlertConsumeHint");
    planUrl = plan.url || null;
  } else if (unconfirmed) {
    planVal = t("tiboUnconfirmedNotice");
    planSub = formatTiboMatchExcerpt(unconfirmed.text, unconfirmed.evidence);
    planUrl = unconfirmed.url || null;
  } else if (tease) {
    planVal = t("tiboTeasedNotice");
    planSub = formatTiboMatchExcerpt(tease.text, tease.matched_keywords || tease.evidence);
    planUrl = tease.url || null;
  }

  const lastOfficial = tibo?.last_official_reset;
  const officialResetAt =
    lastOfficial?.reset_at ??
    lastOfficial?.published_at ??
    (tibo?.last_reset_source === "official_post" ? tibo.last_reset_at : null);
  const officialResetUrl =
    lastOfficial?.url || (tibo?.last_reset_source === "official_post" ? tibo.last_reset_url : null);
  const officialHistoryLine = officialResetAt
    ? t("tiboOfficialLastResetProse", {
        time: formatShortDateTime(officialResetAt),
        age: formatRelativeAge(officialResetAt) || "0s",
      })
    : t("tiboOfficialNoHistory");

  // Part 2: Unannounced off-cycle (non-7-day interval) silent reset inferred from quota
  const lastInferred = tibo?.last_inferred_reset || tibo?.inferred_reset;
  const silentHeadline = lastInferred?.detected_at
    ? t("tiboSilentLastResetProse", {
        time: formatShortDateTime(lastInferred.detected_at),
        age: formatRelativeAge(lastInferred.detected_at) || "0s",
      })
    : t("tiboSilentNoHistory");
  const silentSub = lastInferred?.detected_at
    ? formatTiboInferredDetail(lastInferred, "card")
    : t("tiboSilentNoHistoryHint");

  // Part 3: Transparent multi-signal reset advisory (@thsottiaux + OpenAI Status incidents)
  const adv = tibo?.reset_advisory;
  const advLevel = adv?.level || "none";
  const advLevelLabel =
    advLevel === "confirmed"
      ? t("tiboAdvisoryLevelConfirmed")
      : advLevel === "high"
        ? t("tiboAdvisoryLevelHigh")
        : advLevel === "medium"
          ? t("tiboAdvisoryLevelMedium")
          : advLevel === "low"
            ? t("tiboAdvisoryLevelLow")
            : t("tiboAdvisoryLevelNone");
  const advPillCls =
    advLevel === "confirmed"
      ? "tibo-adv-pill is-confirmed"
      : advLevel === "high" || advLevel === "medium"
        ? "tibo-adv-pill is-signal"
        : advLevel === "low"
          ? "tibo-adv-pill is-low"
          : "tibo-adv-pill";
  const advStatusLine = adv?.status_ok
    ? t("tiboAdvisoryStatusOk", {
        active: adv.active_incident_count ?? 0,
        recent: adv.recent_incident_count ?? 0,
      })
    : t("tiboAdvisoryStatusUnavailable");
  const advFactors = Array.isArray(adv?.factors) ? adv.factors.slice(0, 3) : [];
  const advIncidentUrl = sanitizeTiboExternalUrl(adv?.latest_incident?.url);
  const safePlanUrl = sanitizeTiboExternalUrl(planUrl || officialResetUrl);

  return `<div class="tibo-insight-card">
    <div class="tibo-insight-row">
      <span class="tibo-insight-k">${escapeHtml(t("tiboExplainLabel"))}</span>
      <span class="tibo-insight-v">${escapeHtml(explain)}</span>
    </div>
    <div class="tibo-insight-grid">
      <div class="tibo-insight-stat">
        <span class="tibo-insight-k">${escapeHtml(t("tiboPartOfficialLabel"))}</span>
        <span class="tibo-insight-val mono tabular">${escapeHtml(planVal)}</span>
        ${planSub ? `<span class="tibo-insight-sub">${escapeHtml(planSub)}</span>` : ""}
        <span class="tibo-insight-sub">${escapeHtml(officialHistoryLine)}</span>
        ${
          safePlanUrl
            ? `<button type="button" class="tibo-link-btn" data-open-url="${escapeHtml(safePlanUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboOpenPost"))}</span></button>`
            : ""
        }
      </div>
      <div class="tibo-insight-stat">
        <span class="tibo-insight-k">${escapeHtml(t("tiboPartSilentLabel"))}</span>
        <span class="tibo-insight-val">${escapeHtml(silentHeadline)}</span>
        <span class="tibo-insight-sub">${escapeHtml(silentSub)}</span>
      </div>
      ${renderTiboRecentHistorySection(tibo)}
      <div class="tibo-insight-stat tibo-insight-advisory">
        <div class="tibo-adv-head">
          <span class="tibo-insight-k">${escapeHtml(t("tiboPartAdvisoryLabel"))}</span>
          <span class="${advPillCls}">${escapeHtml(advLevelLabel)}</span>
        </div>
        <span class="tibo-insight-sub">${escapeHtml(advStatusLine)}</span>
        ${
          advFactors.length
            ? `<ul class="tibo-adv-factors">${advFactors
                .map((f) => {
                  const age = f.at ? formatRelativeAge(f.at) : "";
                  const safeFactorUrl = sanitizeTiboExternalUrl(f.url);
                  const factorText = formatTiboMatchExcerpt(f.title, undefined, 130);
                  return `<li><span>${escapeHtml(factorText)}${age ? ` (${escapeHtml(age)})` : ""}</span>${
                    safeFactorUrl
                      ? ` <button type="button" class="tibo-link-btn" data-open-url="${escapeHtml(safeFactorUrl)}">${ICONS.externalLink}</button>`
                      : ""
                  }</li>`;
                })
                .join("")}</ul>`
            : ""
        }
        <span class="tibo-insight-sub">${escapeHtml(t("tiboAdvisoryCycleNote"))}</span>
        ${
          advIncidentUrl
            ? `<button type="button" class="tibo-link-btn" data-open-url="${escapeHtml(advIncidentUrl)}">${ICONS.externalLink}<span>${escapeHtml(t("tiboAdvisoryIncidentLink"))}</span></button>`
            : ""
        }
      </div>
    </div>
  </div>`;
}

export function triggerButtonSpin(button: HTMLElement | null): void {
  if (!button) return;
  button.classList.remove("spin-once");
  void button.offsetWidth;
  button.classList.add("spin-once");
}

export function flashCopyButton(button: HTMLElement | null): void {
  if (!button) return;
  const prevHtml = button.innerHTML;
  button.innerHTML = `<span class="pop-in inline-icon" style="color:var(--fg-ok);">${ICONS.check}</span><span>${escapeHtml(t("copiedShort"))}</span>`;
  window.setTimeout(() => {
    if (button.isConnected) button.innerHTML = prevHtml;
  }, 1400);
}

export function pulseReloaded(elements: (HTMLElement | null | undefined)[]): void {
  for (const el of elements) {
    if (!el) continue;
    el.classList.remove("reloaded-flash");
    void el.offsetWidth;
    el.classList.add("reloaded-flash");
    window.setTimeout(() => el.classList.remove("reloaded-flash"), 420);
  }
}

export function renderModelBadge(model?: string | null): string {
  return `<span class="pill pill-mono pill-model">${escapeHtml(model || "default")}</span>`;
}

export function renderTrackBadge(track?: string | null, reasons?: string[]): string {
  if (track === "direct") {
    return `<span class="pill">${escapeHtml(t("trackDirect"))}</span>`;
  }
  if (track === "dual_plan") {
    return `<span class="pill pill-official">${escapeHtml(t("trackDualPlan"))}</span>`;
  }
  if (track === "wave") {
    return `<span class="pill pill-official">${escapeHtml(t("trackWave"))}</span>`;
  }
  if (track === "escalated") {
    const tip = reasons?.length ? reasons.join(", ") : "";
    return `<span class="pill pill-run" title="${escapeHtml(tip)}">${escapeHtml(t("trackEscalated"))}</span>`;
  }
  return "";
}

export type HotReloadChunkPayload = {
  ok?: boolean;
  build_hash?: string;
  chunk_index?: number;
  total_chunks?: number;
  chunk?: string;
};

export type HotReloadFirstChunkCheck =
  | { status: "invalid" }
  | { status: "up_to_date"; buildHash: string }
  | { status: "needs_reload"; buildHash: string; totalChunks: number; firstChunk: string };

const MAX_HOT_RELOAD_CHUNKS = 64;
const MIN_HOT_RELOAD_BUNDLE_CHARS = 1001;

function isValidChunkEnvelope(
  payload: HotReloadChunkPayload | null | undefined,
  expectedIndex: number,
  expectedTotal?: number,
  expectedHash?: string,
): payload is Required<Pick<HotReloadChunkPayload, "ok" | "build_hash" | "chunk_index" | "total_chunks" | "chunk">> {
  if (!payload || payload.ok !== true) return false;
  if (typeof payload.build_hash !== "string" || !payload.build_hash.trim()) return false;
  if (expectedHash !== undefined && payload.build_hash !== expectedHash) return false;
  if (typeof payload.chunk !== "string" || payload.chunk.length === 0) return false;
  if (typeof payload.chunk_index !== "number" || !Number.isInteger(payload.chunk_index) || payload.chunk_index !== expectedIndex) {
    return false;
  }
  if (
    typeof payload.total_chunks !== "number" ||
    !Number.isInteger(payload.total_chunks) ||
    payload.total_chunks < 1 ||
    payload.total_chunks > MAX_HOT_RELOAD_CHUNKS
  ) {
    return false;
  }
  if (expectedTotal !== undefined && payload.total_chunks !== expectedTotal) return false;
  return true;
}

export function inspectHotReloadFirstChunk(
  first: HotReloadChunkPayload | null | undefined,
  loadedHash?: string | null,
): HotReloadFirstChunkCheck {
  if (!isValidChunkEnvelope(first, 0)) {
    return { status: "invalid" };
  }
  const normalizedLoaded = typeof loadedHash === "string" ? loadedHash.trim() : "";
  if (normalizedLoaded && first.build_hash === normalizedLoaded) {
    return { status: "up_to_date", buildHash: first.build_hash };
  }
  return {
    status: "needs_reload",
    buildHash: first.build_hash,
    totalChunks: first.total_chunks,
    firstChunk: first.chunk,
  };
}

export function assembleVerifiedHotReloadBundle(
  first: HotReloadChunkPayload | null | undefined,
  rest: ReadonlyArray<HotReloadChunkPayload | null | undefined>,
): { ok: true; buildHash: string; code: string } | { ok: false } {
  if (!isValidChunkEnvelope(first, 0)) {
    return { ok: false };
  }
  const totalChunks = first.total_chunks;
  const targetHash = first.build_hash;
  if (rest.length !== totalChunks - 1) {
    return { ok: false };
  }
  const parts: string[] = [first.chunk];
  for (let idx = 0; idx < rest.length; idx += 1) {
    const chunkPayload = rest[idx];
    if (!isValidChunkEnvelope(chunkPayload, idx + 1, totalChunks, targetHash)) {
      return { ok: false };
    }
    parts.push(chunkPayload.chunk);
  }
  const code = parts.join("");
  if (code.trim().length < MIN_HOT_RELOAD_BUNDLE_CHARS) {
    return { ok: false };
  }
  return { ok: true, buildHash: targetHash, code };
}

export function normalizeTelemetrySnapshot<T extends Partial<TelemetrySnapshot>>(raw: T): T & TelemetrySnapshot {
  const rawStats: Partial<TelemetrySnapshot["stats"]> =
    raw && typeof raw.stats === "object" && raw.stats !== null ? raw.stats : {};
  const rawDefaults: Partial<TelemetrySnapshot["defaults"]> =
    raw && typeof raw.defaults === "object" && raw.defaults !== null ? raw.defaults : {};
  const normalizedStats: TelemetrySnapshot["stats"] = {
    today_calls: Number(rawStats.today_calls ?? 0),
    total_calls: Number(rawStats.total_calls ?? 0),
    success_count: Number(rawStats.success_count ?? 0),
    failed_count: Number(rawStats.failed_count ?? 0),
    avg_duration_ms: Number(rawStats.avg_duration_ms ?? 0),
    ...(rawStats.p95_duration_ms !== undefined ? { p95_duration_ms: Number(rawStats.p95_duration_ms ?? 0) } : {}),
    ...(rawStats.daily_7d !== undefined
      ? { daily_7d: Array.isArray(rawStats.daily_7d) ? rawStats.daily_7d : [] }
      : {}),
    total_tokens: Number(rawStats.total_tokens ?? 0),
    input_tokens: Number(rawStats.input_tokens ?? 0),
    cached_input_tokens: Number(rawStats.cached_input_tokens ?? 0),
    output_tokens: Number(rawStats.output_tokens ?? 0),
    reasoning_output_tokens: Number(rawStats.reasoning_output_tokens ?? 0),
    cache_hit_rate: Number(rawStats.cache_hit_rate ?? 0),
    by_model: Array.isArray(rawStats.by_model) ? rawStats.by_model : [],
    ...(Array.isArray(rawStats.by_profile) ? { by_profile: rawStats.by_profile } : {}),
    ...(rawStats.quality_summary && typeof rawStats.quality_summary === "object"
      ? { quality_summary: rawStats.quality_summary }
      : {}),
  };
  const normalizedDefaults: TelemetrySnapshot["defaults"] = {
    default_model: rawDefaults.default_model ?? null,
    default_reasoning_effort: rawDefaults.default_reasoning_effort ?? null,
    codex_exe: rawDefaults.codex_exe ?? null,
  };
  return {
    ...raw,
    active_calls: Array.isArray(raw?.active_calls) ? raw.active_calls : [],
    ...(Array.isArray(raw?.active_waves) ? { active_waves: raw.active_waves } : {}),
    stats: normalizedStats,
    history: Array.isArray(raw?.history) ? raw.history : [],
    ...(raw?.recent_sessions !== undefined || Array.isArray(raw?.recent_sessions)
      ? { recent_sessions: Array.isArray(raw?.recent_sessions) ? raw.recent_sessions : [] }
      : {}),
    defaults: normalizedDefaults,
  } as T & TelemetrySnapshot;
}

const effortLevels: readonly string[] = DEFAULT_REASONING_EFFORTS;

export function effortToneClass(effort?: string | null): string {
  const key = (effort || "").trim().toLowerCase();
  if (!key) return "";
  if (key === "minimal" || key === "low") return "is-effort-low";
  if (key === "medium") return "is-effort-medium";
  if (key === "high") return "is-effort-high";
  if (key === "xhigh" || key === "max") return "is-effort-xhigh";
  if (key === "ultra" || key === "persistent") return "is-effort-ultra";
  return "";
}

export function renderEffortPips(effort?: string | null, count?: number): string {
  const key = effort?.trim().toLowerCase() ?? "";
  const level = effortLevels.indexOf(key) + 1;
  const barLevel = level > 0 ? Math.min(4, level) : (key === "max" || key === "ultra" || key === "persistent" ? 4 : 0);
  const bars = barLevel
    ? `<span class="effort-bars" aria-hidden="true">${[1, 2, 3, 4]
        .map((i) => `<i class="${i <= barLevel ? "on" : ""}" style="height:${4 + i * 2}px"></i>`)
        .join("")}</span>`
    : "";
  const tone = effortToneClass(effort);
  return `<span class="pill pill-effort${tone ? ` ${tone}` : ""}">${escapeHtml(effort || "default")}${bars}${count === undefined ? "" : ` · ${formatTokens(count)}`}</span>`;
}

export function renderColorizedDiff(diffStat: string): string {
  const lines = diffStat.split("\n").map((line) => {
    const stat = line.match(/^(.*?)(\s+\|\s+)(.*)$/);
    const kind = line.startsWith("+") ? "diff-plus" : line.startsWith("-") ? "diff-minus" : "";
    if (kind) return `<span class="${kind}">${escapeHtml(line)}</span>`;
    const color = (value: string) =>
      escapeHtml(value).replace(
        /\++|\u2212+|-+|\d+\s+(?:insertions?|deletions?)\([+-]\)/g,
        (match) => `<span class="${/[+]/.test(match) ? "diff-plus" : "diff-minus"}">${match}</span>`,
      );
    return stat
      ? `<span class="diff-path">${escapeHtml(stat[1])}</span>${escapeHtml(stat[2])}${color(stat[3])}`
      : color(line);
  });
  return `<pre class="detail-pre">${lines.join("\n")}</pre>`;
}

type VialUsage = Pick<TokenUsage, "input_tokens" | "cached_input_tokens" | "output_tokens">;

export function cacheHitRate(usage: VialUsage, engine?: string | null): number {
  const cached = Math.max(0, usage.cached_input_tokens || 0);
  const input = Math.max(0, usage.input_tokens || 0);
  const eng = (engine || "").trim().toLowerCase();
  const isExclusiveInput = eng === "pi" || eng === "claude-code" || eng === "anthropic";
  const denom = isExclusiveInput || cached > input ? input + cached : input;
  return denom > 0 ? Math.min(100, (100 * cached) / denom) : 0;
}

export function renderTokenVial(usage: VialUsage, engine?: string | null): string {
  const cached = Math.max(0, usage.cached_input_tokens || 0);
  const rawInput = Math.max(0, usage.input_tokens || 0);
  const eng = (engine || "").trim().toLowerCase();
  const isExclusiveInput = eng === "pi" || eng === "claude-code" || eng === "anthropic";
  const input = isExclusiveInput || cached > rawInput ? rawInput : Math.max(0, rawInput - cached);
  const output = Math.max(0, usage.output_tokens || 0);
  const total = Math.max(1, cached + input + output);
  const label = `${t("tokensCached")} ${formatTokens(cached)} · ${t("tokensInput")} ${formatTokens(input)} · ${t("tokensOutput")} ${formatTokens(output)}`;
  return `<div class="vial-track" role="img" aria-label="${escapeHtml(label)}" title="${escapeHtml(label)}">
    <span class="vial-seg-cached" style="width:${(100 * cached) / total}%"></span>
    <span class="vial-seg-input" style="width:${(100 * input) / total}%"></span>
    <span class="vial-seg-output" style="width:${(100 * output) / total}%"></span>
  </div>`;
}

export function renderTokenBreakdown(usage?: TokenUsage | null): string {
  if (!usage) return `<span class="muted">${escapeHtml(t("tokensUnavailable"))}</span>`;
  return [
    [t("tokensTotal"), usage.total_tokens],
    [t("tokensInput"), usage.input_tokens],
    [t("tokensCached"), usage.cached_input_tokens],
    [t("tokensOutput"), usage.output_tokens],
    [t("tokensReasoning"), usage.reasoning_output_tokens],
  ]
    .map(([label, tokens]) => `<span>${escapeHtml(label)} <b class="mono tabular">${Number(tokens ?? 0).toLocaleString()}</b></span>`)
    .join("");
}

function splitFilePath(fullPath: string): { dir: string; name: string } {
  const normalized = fullPath.replaceAll("\\", "/");
  const idx = normalized.lastIndexOf("/");
  if (idx === -1) return { dir: "", name: normalized };
  return { dir: normalized.slice(0, idx + 1), name: normalized.slice(idx + 1) };
}

function fileStatusTone(status: string): string {
  const s = status.toUpperCase();
  if (s.includes("A") || s === "??") return "fs-add";
  if (s.includes("D")) return "fs-del";
  return "fs-mod";
}

export function renderFileChips(files?: ChangedFile[], totalCount?: number): string {
  if (!files?.length) return "";
  const extra = typeof totalCount === "number" && totalCount > files.length ? totalCount - files.length : 0;
  return `<div class="chips">${files
    .map(({ path, status }) => {
      const { dir, name } = splitFilePath(path);
      const badge = status === "??" ? "A" : status.slice(0, 1).toUpperCase() || "M";
      return `<button type="button" class="file-chip" data-file="${escapeHtml(path)}" title="${escapeHtml(t("openFileTitle", { path }))}">
        <span class="file-badge ${fileStatusTone(status)}">${escapeHtml(badge)}</span>
        <span class="file-path">${dir ? `<span class="file-dir">${escapeHtml(dir)}</span>` : ""}<span class="file-name">${escapeHtml(name)}</span></span>
      </button>`;
    })
    .join("")}${extra > 0 ? `<span class="file-chip file-chip-more mono" title="${escapeHtml(`${totalCount} files total`)}">+${extra}</span>` : ""}</div>`;
}

export function renderStepsStrip(steps?: CallStep[], maxCount = 4): string {
  if (!steps?.length) return "";
  const shown = steps.slice(-maxCount);
  return `<div class="steps-strip">${shown
    .map(
      (step, i) => `
      ${i > 0 ? '<span class="step-arrow" aria-hidden="true">→</span>' : ""}
      <span class="step-pill ${i === shown.length - 1 ? "is-latest" : ""}" title="${escapeHtml(step.kind)}">
        <time class="step-time mono tabular" datetime="${escapeHtml(step.ts)}">${escapeHtml(formatClockTime(step.ts))}</time>
        <span>${escapeHtml(step.label)}</span>
      </span>`,
    )
    .join("")}</div>`;
}

let toastTimer: number | undefined;

export function showToast(message: string, isError = false, durationMs?: number): void {
  let toast = document.getElementById("fg-toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "fg-toast";
    toast.setAttribute("role", "status");
    toast.addEventListener("click", () => {
      window.clearTimeout(toastTimer);
      toast!.hidden = true;
    });
    document.body.append(toast);
  }
  window.clearTimeout(toastTimer);
  toast.classList.toggle("is-error", Boolean(isError));
  toast.hidden = false;
  toast.textContent = message;
  const ttl =
    typeof durationMs === "number" && Number.isFinite(durationMs) && durationMs > 0
      ? durationMs
      : isError
        ? 4200
        : 2800;
  toastTimer = window.setTimeout(() => {
    toast!.hidden = true;
  }, ttl);
}

async function copyText(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    return;
  } catch {
    // Embedded hosts can deny clipboard API access.
  }
  const focused = document.activeElement;
  const field = document.createElement("textarea");
  field.value = text;
  field.readOnly = true;
  field.style.cssText = "position:fixed;opacity:0";
  document.body.append(field);
  field.select();
  try {
    if (!document.execCommand("copy")) throw new Error("Clipboard unavailable");
  } finally {
    field.remove();
    if (focused instanceof HTMLElement) focused.focus({ preventScroll: true });
  }
}

export async function copyWithFeedback(text: string, label: string, successToast?: string): Promise<void> {
  try {
    await copyText(text);
    showToast(successToast || t("copied", { label }));
  } catch {
    showToast(t("clipboardUnavailable", { label, value: text }), true);
  }
}

function resolveFile(cwd: string, relPath: string): { uri: string; path: string } | null {
  const slash = (value: string) => value.replaceAll("\\", "/");
  const absolute = /^(?:[a-z]:\/|\/)/i;
  const file = slash(relPath);
  const full = absolute.test(file) ? file : `${slash(cwd).replace(/\/$/, "")}/${file}`;
  if (!absolute.test(file) && !absolute.test(slash(cwd))) return null;
  const drive = /^[a-z]:\//i.test(full);
  const unc = full.startsWith("//");
  const encoded = full
    .split("/")
    .map((part, i) => (drive && i === 0 ? part : encodeURIComponent(part)))
    .join("/");
  const url = new URL(`file:${drive ? "///" : unc ? "" : "//"}${encoded}`);
  const path = decodeURIComponent(url.pathname);
  return {
    uri: url.href,
    path: drive
      ? path.slice(1).replaceAll("/", "\\")
      : unc
        ? `\\\\${url.host}${path.replaceAll("/", "\\")}`
        : path,
  };
}

const auxPaneResult = unknownResult();

type VendorRequestCapableApp = App & {
  request?: (
    request: { method: string; params?: Record<string, unknown> },
    resultSchema: unknown,
    options?: { timeout?: number },
  ) => Promise<unknown>;
};

export async function openFileInAuxPane(app: App, cwd: string, relPath: string): Promise<void> {
  let file: ReturnType<typeof resolveFile> = null;
  try {
    file = resolveFile(cwd, relPath);
    const vendorApp = app as VendorRequestCapableApp;
    if (file && typeof vendorApp.request === "function") {
      const request = {
        method: "com.google.antigravity/toggle-aux-pane",
        params: { tabType: "fileView", uri: file.uri },
      };
      const result = await vendorApp.request(request, auxPaneResult, {
        timeout: 2500,
      });
      if (result && typeof result === "object" && "success" in result && result.success === false) {
        throw new Error("File view unavailable");
      }
      showToast(t("openedFileView"));
      return;
    }
  } catch {
    // Hosts without the vendor method fall back to copying the file path.
  }
  await copyWithFeedback(file?.path || relPath, "Path");
}

export function renderMiniRingSvg(remainingPct: number, toneColor: string, size = 28): string {
  const r = size <= 16 ? 5.2 : 11;
  const half = size / 2;
  const stroke = size <= 16 ? 2 : 2.5;
  const c = 2 * Math.PI * r;
  const clamped = Math.max(0, Math.min(100, remainingPct));
  const offset = c * (1 - clamped / 100);
  const cls = size <= 16 ? "mini-ring" : "quota-ring";
  return `<svg class="${cls}" viewBox="0 0 ${size} ${size}" aria-hidden="true">
    <circle cx="${half}" cy="${half}" r="${r}" fill="none" stroke="var(--fg-border-strong)" stroke-width="${stroke}" opacity="0.42"/>
    <circle cx="${half}" cy="${half}" r="${r}" fill="none" stroke="${toneColor}" stroke-width="${stroke}"
      stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"
      transform="rotate(-90 ${half} ${half})" style="transition:stroke-dashoffset 360ms cubic-bezier(.22,1,.36,1);"/>
  </svg>`;
}

export function resolvePhaseColor(phase: OrbState): string {
  switch (phase) {
    case "coding":
    case "handed_back":
      return "var(--fg-info)";
    case "executing":
    case "waiting_reset":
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

export function resolvePhaseBadgeLabel(phase: OrbState): string {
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
    case "handed_back":
      return t("phaseHandedBack");
    case "waiting_reset":
      return t("phaseWaitingReset");
    case "failed":
      return t("phaseFailed");
    default:
      return t("phaseIdle");
  }
}

export function resolvePhaseTitle(phase: OrbState, elapsed: string): string {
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
    case "handed_back":
      return t("orbHandedBack");
    case "waiting_reset":
      return t("orbWaitingReset");
    case "failed":
      return t("orbFailed");
    default:
      return t("orbIdle");
  }
}

export function resolveUpdateReminderKey(status: UpdateStatusPayload | null | undefined): string {
  if (!status || !status.ok || !status.has_update || status.updated) return "";
  if (typeof status.update_key === "string" && status.update_key.trim()) {
    return status.update_key.trim();
  }
  const latest = (status.latest_version || "").trim().replace(/^v/i, "");
  const current = (status.current_version || "").trim().replace(/^v/i, "");
  const commit = (status.remote_commit || "").trim();
  if (commit) {
    if (latest && latest !== current) return `v${latest}@${commit}`;
    return `git:${commit}`;
  }
  if (latest) return `v${latest}`;
  return "";
}

export function shouldShowUpdateReminder(
  status: UpdateStatusPayload | null | undefined,
  dismissedVersion?: string | null,
): boolean {
  const key = resolveUpdateReminderKey(status);
  if (!key) return false;
  const dismissed = typeof dismissedVersion === "string" ? dismissedVersion.trim() : "";
  return dismissed !== key;
}

export function normalizeSharedUserPrefs(
  raw: Partial<UserPrefsPayload> | null | undefined,
  defaults: UserPrefsPayload,
  fallbackRoutingPolicy?: RoutingPolicyPayload,
): UserPrefsPayload {
  const src = raw || {};
  const stg = src.auto_effort_by_stage;
  return {
    codex_enabled: Boolean(src.codex_enabled),
    execution_engine: normalizeExecutionEngine(src.execution_engine),
    stage_bindings: normalizeStageBindings(src.stage_bindings),
    sidebar_engine_visibility: normalizeSidebarEngineVisibility(src.sidebar_engine_visibility),
    default_profile: normalizeDefaultProfile(src.default_profile),
    collaboration_intensity: normalizeCollaborationIntensity(
      (src as Record<string, unknown>).collaboration_intensity ?? (src as Record<string, unknown>).execution_bias,
    ),
    default_autonomy: normalizeAutonomyLevel(src.default_autonomy),
    quota_elasticity: normalizeQuotaElasticity(src.quota_elasticity),
    profile_model_overrides: normalizeProfileModelOverrides(src.profile_model_overrides),
    mode: src.mode === "manual" ? "manual" : "auto",
    manual_model: src.manual_model ?? defaults.manual_model,
    manual_reasoning_effort: src.manual_reasoning_effort ?? defaults.manual_reasoning_effort,
    auto_primary_model: src.auto_primary_model || defaults.auto_primary_model,
    auto_review_model: src.auto_review_model ?? "",
    auto_effort_by_stage: {
      plan: stg?.plan || defaults.auto_effort_by_stage.plan,
      execute: stg?.execute || defaults.auto_effort_by_stage.execute,
      review: stg?.review || defaults.auto_effort_by_stage.review,
    },
    block_high_cost_models: src.block_high_cost_models ?? false,
    auto_check_update: src.auto_check_update !== undefined ? Boolean(src.auto_check_update) : (defaults.auto_check_update ?? true),
    dismissed_update_version:
      typeof src.dismissed_update_version === "string" ? src.dismissed_update_version.trim() : "",
    slim_codex_runtime: src.slim_codex_runtime !== false,
    sidebar_default_view: src.sidebar_default_view === "session" ? "session" : "all",
    quota_guard_5h_min_remaining_percent: Number(src.quota_guard_5h_min_remaining_percent ?? 5),
    quota_exhausted_behavior: normalizeExhaustedBehavior(src.quota_exhausted_behavior),
    handback_wrapup_owner: normalizeWrapupOwner(src.handback_wrapup_owner),
    codex_wrapup_reserve_percent: normalizeWrapupReservePct(src.codex_wrapup_reserve_percent),
    global_codex_enabled: src.global_codex_enabled !== undefined ? Boolean(src.global_codex_enabled) : undefined,
    global_quota_exhausted_behavior:
      src.global_quota_exhausted_behavior !== undefined
        ? normalizeExhaustedBehavior(src.global_quota_exhausted_behavior)
        : undefined,
    tibo_monitor_enabled: src.tibo_monitor_enabled !== false,
    account_rotation_enabled: src.account_rotation_enabled !== false,
    account_proactive_earliest_reset: Boolean(src.account_proactive_earliest_reset),
    codex_accounts: Array.isArray(src.codex_accounts) ? src.codex_accounts : [],
    codex_account_id:
      typeof src.codex_account_id === "string" && src.codex_account_id.trim()
        ? src.codex_account_id.trim()
        : null,
    daily_warmup: src.daily_warmup,
    orchestration_note: src.orchestration_note ?? "",
    reset_credit_policy: normalizeResetCreditPolicy(src.reset_credit_policy),
    routing_policy: src.routing_policy ?? fallbackRoutingPolicy,
    prefs_scope: src.prefs_scope === "session" ? "session" : "global",
    session_key: typeof src.session_key === "string" && src.session_key.trim() ? src.session_key.trim() : null,
    has_session_override: Boolean(src.has_session_override),
    has_policy_override:
      src.has_policy_override !== undefined
        ? Boolean(src.has_policy_override)
        : Array.isArray(src.session_override_keys)
          ? src.session_override_keys.some((k) => k !== "codex_enabled" && k !== "codex_account_id")
          : Boolean(src.has_session_override),
    session_override_keys: Array.isArray(src.session_override_keys)
      ? src.session_override_keys.filter((k): k is string => typeof k === "string" && k.trim().length > 0)
      : undefined,
    session_override_count: Number(src.session_override_count ?? 0),
  };
}

export const FROSTED_BASE_CSS = `
:root {
  --fg-bg: #f3f4f0;
  --fg-surface: #fbfbfa;
  --fg-surface-2: #f4f5f1;
  --fg-surface-soft: #f7f8f4;
  --fg-text: var(--color-text-primary, #1f2933);
  --fg-muted: var(--color-text-secondary, #52606d);
  --fg-subtle: var(--color-text-tertiary, #6b7785);
  --fg-border: rgba(31, 41, 51, 0.085);
  --fg-border-strong: rgba(31, 41, 51, 0.16);
  --fg-accent: #2f66c4;
  --fg-accent-ink: #ffffff;
  --fg-ok: #1d8a5e;
  --fg-warn: #b86e14;
  --fg-err: #c93b3b;
  --fg-info: #1b78a8;
  --fg-violet: #6d4ec7;
  --fg-bar-1: #2f66c4;
  --fg-bar-2: #1d8a5e;
  --fg-shadow: 0 1px 0 rgba(255, 255, 255, 0.78) inset, 0 1px 2px rgba(31, 41, 51, 0.04), 0 8px 24px rgba(31, 41, 51, 0.045);
  --fg-shadow-lift: 0 1px 0 rgba(255, 255, 255, 0.85) inset, 0 4px 12px rgba(31, 41, 51, 0.06), 0 14px 32px rgba(31, 41, 51, 0.06);
  --fg-glass: linear-gradient(180deg, rgba(255, 255, 255, 0.94), rgba(251, 251, 250, 0.96));
  --fg-radius: 15px;
  --fg-radius-sm: 10px;
  --fg-mono: var(--font-mono, "Cascadia Code", "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Microsoft YaHei UI", monospace);
  --fg-sans: var(--font-sans, "Segoe UI Variable Text", "Segoe UI", -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif);
  --fg-fs-xs: 11.5px;
  --fg-fs-sm: 12px;
  --fg-fs-base: 13px;
  --fg-fs-md: 14px;
  --fg-fs-lg: 15.5px;
  --fg-fs-xl: 20px;
  --fg-w-regular: 400;
  --fg-w-medium: 500;
  --fg-w-semibold: 600;
  --fg-w-bold: 700;
  --fg-lh-tight: 1.3;
  --fg-lh-base: 1.55;
  --fg-scroll-thumb: rgba(31, 41, 51, 0.16);
  --fg-scroll-thumb-hover: rgba(31, 41, 51, 0.30);
}
[data-theme="dark"] {
  --fg-bg: #12151a;
  --fg-surface: #181c23;
  --fg-surface-2: #1f242e;
  --fg-surface-soft: #1b2029;
  --fg-text: var(--color-text-primary, #dce3ec);
  --fg-muted: var(--color-text-secondary, #9aa6b8);
  --fg-subtle: var(--color-text-tertiary, #7b8799);
  --fg-border: rgba(220, 227, 236, 0.09);
  --fg-border-strong: rgba(220, 227, 236, 0.18);
  --fg-accent: #6ea8f7;
  --fg-accent-ink: #0f1724;
  --fg-ok: #4cc99b;
  --fg-warn: #e8b44c;
  --fg-err: #ef7d7d;
  --fg-info: #56bdf0;
  --fg-violet: #b392f0;
  --fg-bar-1: #6ea8f7;
  --fg-bar-2: #4cc99b;
  --fg-shadow: 0 1px 0 rgba(255, 255, 255, 0.06) inset, 0 10px 28px rgba(0, 0, 0, 0.34);
  --fg-shadow-lift: 0 1px 0 rgba(255, 255, 255, 0.09) inset, 0 14px 36px rgba(0, 0, 0, 0.44);
  --fg-glass: linear-gradient(180deg, rgba(28, 33, 42, 0.94), rgba(24, 28, 35, 0.97));
  --fg-scroll-thumb: rgba(220, 227, 236, 0.18);
  --fg-scroll-thumb-hover: rgba(220, 227, 236, 0.32);
}
* { box-sizing: border-box; scrollbar-width: thin; scrollbar-color: var(--fg-scroll-thumb) transparent; }
html:not([data-ready="1"]) *, html:not([data-ready="1"]) *::before, html:not([data-ready="1"]) *::after { transition: none !important; }
*::-webkit-scrollbar { width: 6px; height: 6px; }
*::-webkit-scrollbar-track { background: transparent; }
*::-webkit-scrollbar-thumb { background: var(--fg-scroll-thumb); border-radius: 999px; }
*::-webkit-scrollbar-thumb:hover { background: var(--fg-scroll-thumb-hover); }
*::-webkit-scrollbar-button { display: none; width: 0; height: 0; }
*::-webkit-scrollbar-corner { background: transparent; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--fg-bg);
  color: var(--fg-text);
  font-family: var(--fg-sans);
  font-size: var(--fg-fs-base);
  font-weight: var(--fg-w-regular);
  line-height: var(--fg-lh-base);
  -webkit-text-size-adjust: 100%;
  text-size-adjust: 100%;
  text-rendering: optimizeLegibility;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}
.mono { font-family: var(--fg-mono); }
.tabular { font-variant-numeric: tabular-nums; }
.muted { color: var(--fg-muted); }
.subtle { color: var(--fg-subtle); }
.brand-logo { width: 20px; height: 20px; color: var(--fg-accent); flex: none; }
.icon-xs { width: 13px; height: 13px; flex: none; display: inline-block; }
.icon-sm { width: 14px; height: 14px; flex: none; display: inline-block; }
.icon-md { width: 15px; height: 15px; flex: none; display: inline-block; }
.inline-icon { display: inline-flex; align-items: center; }
.agent-icon {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
  flex: none;
  line-height: 0;
  color: var(--agent-tone, var(--fg-muted));
}
.agent-icon-svg {
  width: 100%;
  height: 100%;
  display: block;
}
.agent-icon.is-xs { width: 12px; height: 12px; }
.agent-icon.is-sm { width: 15px; height: 15px; }
.agent-icon.is-md { width: 18px; height: 18px; }
.agent-icon.is-lg { width: 22px; height: 22px; }
.agent-icon.is-framed {
  border-radius: 6px;
  background: var(--fg-surface);
  border: 1px solid var(--fg-border);
}
.agent-icon.is-framed.is-xs { width: 16px; height: 16px; padding: 2px; border-radius: 4.5px; }
.agent-icon.is-framed.is-sm { width: 22px; height: 22px; padding: 3px; border-radius: 6px; }
.agent-icon.is-framed.is-md { width: 26px; height: 26px; padding: 4px; border-radius: 7.5px; }
.agent-icon.is-framed.is-lg { width: 32px; height: 32px; padding: 5.5px; border-radius: 9px; }
.agent-icon.is-tone-codex { --agent-tone: var(--fg-text); }
.agent-icon.is-tone-pi { --agent-tone: var(--fg-violet); }
.agent-icon.is-tone-claude { --agent-tone: #d97757; }
.agent-icon.is-tone-gemini { --agent-tone: var(--fg-info); }
.agent-icon.is-tone-opencode { --agent-tone: var(--fg-text); }
.agent-icon.is-tone-custom { --agent-tone: var(--fg-accent); }
.agent-icon.is-framed.is-tone-custom {
  background: color-mix(in srgb, var(--fg-accent) 10%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--fg-accent) 24%, var(--fg-border));
}
.agent-icon-status {
  position: absolute;
  right: -2px;
  bottom: -2px;
  width: 6.5px;
  height: 6.5px;
  border-radius: 999px;
  background: var(--fg-subtle);
  box-shadow: 0 0 0 1.5px var(--fg-surface);
}
.agent-icon-status.is-ready { background: var(--fg-ok); }
.agent-icon-status.is-missing { background: var(--fg-warn); }
.agent-icon-status.is-disabled { background: var(--fg-subtle); }

.fg-shell {
  background: var(--fg-glass, var(--fg-surface));
  border: 1px solid var(--fg-border);
  border-radius: var(--fg-radius);
  box-shadow: var(--fg-shadow);
  min-width: 0;
  transition: transform 200ms cubic-bezier(.22,1,.36,1), border-color 180ms ease, box-shadow 200ms ease;
}
@media (hover: hover) {
  .fg-lift:hover {
    transform: translateY(-2px);
    border-color: var(--fg-border-strong);
    box-shadow: var(--fg-shadow-lift, var(--fg-shadow));
  }
}
.fg-live-glow {
  border-color: color-mix(in srgb, var(--fg-accent) 34%, var(--fg-border));
  box-shadow: var(--fg-shadow), 0 0 0 1px color-mix(in srgb, var(--fg-accent) 14%, transparent);
}
${POPOVER_UI_CSS}

.fg-accordion {
  display: grid; gap: 0;
  border-radius: 11px;
  border: 1px solid var(--fg-border);
  background: color-mix(in srgb, var(--fg-surface-2) 55%, var(--fg-surface));
  transition: border-color 160ms ease, background 160ms ease;
  overflow: visible;
}
.fg-accordion.is-open {
  border-color: var(--fg-border-strong);
  background: color-mix(in srgb, var(--fg-surface) 92%, var(--fg-surface-2));
}
.fg-accordion.is-dirty {
  border-color: color-mix(in srgb, var(--fg-warn) 50%, var(--fg-border));
}
.fg-acc-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 9px 11px; min-height: 38px;
}
.fg-acc-head-left {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; flex: 1;
}
.fg-acc-title {
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text);
  display: inline-flex; align-items: center; gap: 6px;
}
.fg-acc-head-right {
  display: inline-flex; align-items: center; gap: 6px; flex: none;
}
.fg-acc-body {
  display: grid; gap: 9px;
  padding: 9px 11px 11px;
  border-top: 1px solid var(--fg-border);
}
.fg-sticky-bar {
  position: sticky; bottom: 8px; z-index: 25;
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px 10px;
  padding: 9px 13px; border-radius: 12px;
  background: color-mix(in srgb, var(--fg-surface) 88%, transparent);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid color-mix(in srgb, var(--fg-warn) 42%, var(--fg-border-strong));
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.14);
  animation: fg-popin 200ms cubic-bezier(.22,1,.36,1);
}
.fg-sticky-label {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); color: var(--fg-warn);
}
.fg-sticky-actions {
  display: inline-flex; align-items: center; gap: 6px; margin-left: auto;
}
.fg-select-styled {
  appearance: none; -webkit-appearance: none;
  background-color: var(--fg-surface);
  background-image: linear-gradient(45deg, transparent 50%, var(--fg-subtle) 50%), linear-gradient(135deg, var(--fg-subtle) 50%, transparent 50%) !important;
  background-position: calc(100% - 15px) 50%, calc(100% - 10px) 50% !important;
  background-size: 5px 5px, 5px 5px !important;
  background-repeat: no-repeat !important;
  padding-right: 30px !important;
  cursor: pointer;
}
.fg-select-styled:focus, .orch-input:focus, .sb-input:focus {
  outline: none;
  border-color: var(--fg-accent);
  box-shadow: 0 0 0 2.5px color-mix(in srgb, var(--fg-accent) 20%, transparent);
}

.shimmer-bar { position: relative; overflow: hidden; }
.shimmer-bar::after {
  content: ""; position: absolute; inset: 0;
  background: linear-gradient(105deg, transparent 20%, rgba(255,255,255,0.42) 50%, transparent 80%);
  transform: translateX(-100%);
  animation: fg-shimmer 2.1s cubic-bezier(.4,0,.2,1) infinite;
}
@keyframes fg-shimmer { 0% { transform: translateX(-100%); } 100% { transform: translateX(120%); } }
.spin-once svg { animation: fg-spin360 560ms cubic-bezier(.34,1.3,.64,1); }
.is-spinning svg { animation: fg-spin360 720ms linear infinite; }
@keyframes fg-spin360 { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
.pop-in { animation: fg-popin 240ms cubic-bezier(.22,1.4,.36,1); }
@keyframes fg-popin { from { transform: scale(0.7); opacity: 0; } to { transform: scale(1); opacity: 1; } }

.top-loader {
  position: relative; height: 2px; width: 100%; overflow: hidden;
  background: transparent; opacity: 0; transition: opacity 180ms ease;
}
.top-loader.is-active { opacity: 1; }
.top-loader::after {
  content: ""; position: absolute; top: 0; bottom: 0; left: -38%; width: 38%;
  border-radius: 999px;
  background: linear-gradient(90deg, transparent, var(--fg-accent), transparent);
  animation: fg-top-slide 1.05s cubic-bezier(.4,0,.2,1) infinite;
}
@keyframes fg-top-slide { 0% { left: -38%; } 100% { left: 100%; } }

.is-reloading {
  position: relative; overflow: hidden;
  opacity: 0.74; transition: opacity 160ms ease;
}
.is-reloading::after {
  content: ""; position: absolute; inset: 0; pointer-events: none;
  background: linear-gradient(105deg, transparent 25%, color-mix(in srgb, var(--fg-accent) 10%, transparent) 50%, transparent 75%);
  transform: translateX(-100%);
  animation: fg-shimmer 1.1s ease-in-out infinite;
}
.reloaded-flash {
  animation: fg-reloaded 400ms ease-out;
}
@keyframes fg-reloaded {
  0% { box-shadow: 0 0 0 1.5px color-mix(in srgb, var(--fg-accent) 42%, transparent); }
  100% { box-shadow: none; }
}

.skeleton {
  border-radius: 8px;
  background: linear-gradient(90deg, var(--fg-surface-2) 25%, color-mix(in srgb, var(--fg-border-strong) 40%, var(--fg-surface-2)) 50%, var(--fg-surface-2) 75%);
  background-size: 200% 100%;
  animation: fg-skel 1.4s ease-in-out infinite;
}
@keyframes fg-skel { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }

.controls { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }

.pill {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 2px 9px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium); line-height: 1.45;
  background: var(--fg-surface-soft);
  border: 1px solid var(--fg-border);
  color: var(--fg-muted);
  white-space: nowrap;
}
.pill-mono { font-family: var(--fg-mono); color: var(--fg-text); }
.pill-run { color: var(--fg-warn); background: color-mix(in srgb, var(--fg-warn) 12%, transparent); border-color: color-mix(in srgb, var(--fg-warn) 26%, transparent); }
.pill-ok { color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 12%, transparent); border-color: color-mix(in srgb, var(--fg-ok) 26%, transparent); }
.pill-info { color: var(--fg-info); background: color-mix(in srgb, var(--fg-info) 12%, transparent); border-color: color-mix(in srgb, var(--fg-info) 26%, transparent); }
.pill-err { color: var(--fg-err); background: color-mix(in srgb, var(--fg-err) 12%, transparent); border-color: color-mix(in srgb, var(--fg-err) 26%, transparent); }
.pill-official { color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 10%, transparent); border-color: color-mix(in srgb, var(--fg-ok) 22%, transparent); }
.pill-effort.is-effort-low { color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-ok) 30%, transparent); }
.pill-effort.is-effort-medium { color: var(--fg-info); background: color-mix(in srgb, var(--fg-info) 11%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-info) 30%, transparent); }
.pill-effort.is-effort-high { color: var(--fg-warn); background: color-mix(in srgb, var(--fg-warn) 12%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-warn) 34%, transparent); }
.pill-effort.is-effort-xhigh { color: var(--fg-violet); background: color-mix(in srgb, var(--fg-violet) 12%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-violet) 34%, transparent); }
.pill-effort.is-effort-ultra { color: var(--fg-err); background: color-mix(in srgb, var(--fg-err) 12%, var(--fg-surface)); border-color: color-mix(in srgb, var(--fg-err) 36%, transparent); }

.dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; flex: none; }
.dot-pulse { animation: fg-pulse 1.6s ease-in-out infinite; }
@keyframes fg-pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: .4; transform: scale(.82); } }

.effort-bars { display: inline-flex; align-items: flex-end; gap: 2px; margin-left: 2px; }
.effort-bars i { display: block; width: 2.5px; border-radius: 1px; background: color-mix(in srgb, currentColor 24%, var(--fg-border-strong)); }
.effort-bars i.on { background: currentColor; opacity: 0.9; }

.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  padding: 5px 10px; border-radius: 9px;
  border: 1px solid var(--fg-border);
  background: var(--fg-surface);
  color: var(--fg-text);
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); line-height: 1.25;
  cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease, opacity 140ms ease, transform 120ms ease;
}
.btn:hover { background: var(--fg-surface-2); border-color: var(--fg-border-strong); }
.btn:active { transform: scale(0.98); }
.btn:disabled { opacity: 0.5; cursor: default; }
.btn-subtle { background: transparent; color: var(--fg-muted); }
.btn-subtle:hover { background: var(--fg-surface-2); color: var(--fg-text); }
.btn-primary, .btn[aria-pressed="true"] {
  background: var(--fg-accent); color: var(--fg-accent-ink); border-color: transparent;
}
.btn-danger { color: var(--fg-err); background: transparent; }
.btn-danger:hover { background: color-mix(in srgb, var(--fg-err) 8%, transparent); border-color: color-mix(in srgb, var(--fg-err) 28%, transparent); }

.segmented {
  display: inline-flex; align-items: center; gap: 2px;
  padding: 3px; border-radius: 10px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
}
.seg-btn {
  padding: 4px 10px; border-radius: 7px; border: 0;
  background: transparent; color: var(--fg-muted);
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); line-height: 1.25; cursor: pointer;
  transition: background 140ms ease, color 140ms ease;
}
.seg-btn[aria-selected="true"], .seg-btn[aria-pressed="true"] {
  background: var(--fg-surface); color: var(--fg-text);
  box-shadow: 0 1px 2px rgba(0,0,0,0.08);
}

.vial-track {
  display: flex; gap: 2px; height: 6px; border-radius: 999px;
  overflow: hidden; background: var(--fg-surface-2); min-width: 72px;
}
.vial-seg-cached { background: var(--fg-bar-1); }
.vial-seg-input { background: color-mix(in srgb, var(--fg-bar-1) 42%, var(--fg-subtle)); }
.vial-seg-output { background: var(--fg-bar-2); }

.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.file-chip {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 3px 9px 3px 5px; border-radius: 9px;
  border: 1px solid var(--fg-border);
  background: var(--fg-surface-2);
  color: var(--fg-text);
  font-family: var(--fg-mono); font-size: var(--fg-fs-sm); line-height: 1.35;
  cursor: pointer; max-width: 100%;
  transition: border-color 140ms ease, background 140ms ease;
}
.file-chip:hover { border-color: var(--fg-border-strong); background: var(--fg-surface); }
.file-chip-more { cursor: default; color: var(--fg-muted); padding: 3px 8px; }
.file-chip-more:hover { border-color: var(--fg-border); background: var(--fg-surface-2); }
.file-badge {
  display: inline-flex; align-items: center; justify-content: center;
  width: 18px; height: 18px; border-radius: 5px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); flex: none;
}
.fs-add { color: var(--fg-ok); background: color-mix(in srgb, var(--fg-ok) 14%, transparent); }
.fs-mod { color: var(--fg-info); background: color-mix(in srgb, var(--fg-info) 14%, transparent); }
.fs-del { color: var(--fg-err); background: color-mix(in srgb, var(--fg-err) 14%, transparent); }
.file-path { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.file-dir { color: var(--fg-subtle); }
.file-name { color: var(--fg-text); font-weight: var(--fg-w-semibold); }

.steps-strip { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
.step-arrow { color: var(--fg-subtle); font-size: var(--fg-fs-xs); }
.step-pill {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 2px 8px; border-radius: 8px;
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
  color: var(--fg-muted); font-size: var(--fg-fs-xs); max-width: 100%;
}
.step-pill.is-latest { color: var(--fg-text); border-color: var(--fg-border-strong); }
.step-time { color: var(--fg-subtle); font-size: var(--fg-fs-xs); }

.detail-pre {
  margin: 0; padding: 10px 12px; border-radius: var(--fg-radius-sm);
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
  font-family: var(--fg-mono); font-size: var(--fg-fs-sm); line-height: var(--fg-lh-base); overflow-x: auto; white-space: pre-wrap; overflow-wrap: anywhere;
}
.diff-plus { color: var(--fg-ok); }
.diff-minus { color: var(--fg-err); }
.diff-path { color: var(--fg-text); font-weight: var(--fg-w-semibold); }

.md-body {
  padding: 10px 12px; border-radius: var(--fg-radius-sm);
  background: var(--fg-surface-2); border: 1px solid var(--fg-border);
  font-size: var(--fg-fs-base); line-height: 1.62; color: var(--fg-text);
  display: grid; gap: 7px;
}
.md-body p, .md-body ul { margin: 0; }
.md-body ul { padding-left: 18px; display: grid; gap: 3px; color: var(--fg-muted); }
.md-h { font-weight: var(--fg-w-semibold); font-size: var(--fg-fs-base); color: var(--fg-text); }
.md-code {
  font-family: var(--fg-mono); font-size: var(--fg-fs-xs);
  padding: 1px 5px; border-radius: 5px;
  color: color-mix(in srgb, var(--sb-brand, var(--fg-accent)) 82%, var(--fg-text));
  background: color-mix(in srgb, var(--sb-brand, var(--fg-accent)) 8%, var(--fg-surface));
  border: 1px solid color-mix(in srgb, var(--sb-brand, var(--fg-accent)) 20%, var(--fg-border));
}
.md-file-pill {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 0 6px; margin: 0 1px; border-radius: 5px;
  border: 1px solid color-mix(in srgb, var(--sb-brand, var(--fg-accent)) 26%, transparent);
  background: color-mix(in srgb, var(--sb-brand, var(--fg-accent)) 9%, var(--fg-surface));
  color: var(--sb-brand, var(--fg-accent));
  font-family: var(--fg-mono); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  line-height: 1.5; cursor: pointer; vertical-align: baseline;
  max-width: 100%; overflow-wrap: anywhere; text-align: left;
  transition: background 140ms ease, border-color 140ms ease;
}
.md-file-pill:hover {
  background: color-mix(in srgb, var(--sb-brand, var(--fg-accent)) 16%, var(--fg-surface));
  border-color: color-mix(in srgb, var(--sb-brand, var(--fg-accent)) 45%, transparent);
}
.md-link {
  color: var(--fg-accent); text-decoration: underline;
  text-underline-offset: 2px;
}
.md-link:hover { opacity: 0.85; }
.md-table-wrap {
  width: 100%; overflow-x: auto; border-radius: 8px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
}
.md-table {
  width: 100%; border-collapse: collapse; font-size: var(--fg-fs-xs);
  line-height: 1.45;
}
.md-table th, .md-table td {
  padding: 6px 9px; text-align: left;
  border-bottom: 1px solid color-mix(in srgb, var(--fg-border) 75%, transparent);
}
.md-table th {
  font-weight: var(--fg-w-semibold); color: var(--fg-text);
  background: var(--fg-surface-2);
}
.md-table tr:last-child td { border-bottom: none; }

.tokens { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: var(--fg-fs-sm); color: var(--fg-muted); }
.tokens b { color: var(--fg-text); font-weight: var(--fg-w-semibold); }

#fg-toast {
  position: fixed; right: 12px; bottom: 12px; z-index: 50;
  max-width: min(360px, calc(100vw - 24px)); box-sizing: border-box;
  padding: 8px 12px; border-radius: 10px;
  background: var(--fg-text); color: var(--fg-bg);
  border: 1px solid transparent;
  font-size: var(--fg-fs-sm); line-height: 1.48; font-weight: var(--fg-w-medium);
  overflow-wrap: anywhere; word-break: break-word;
  box-shadow: 0 8px 24px rgba(0,0,0,0.22);
  cursor: pointer;
}
#fg-toast.is-error {
  border-color: color-mix(in srgb, var(--fg-err) 65%, transparent);
}
.btn-icon-only {
  width: 26px; padding: 0 !important; justify-content: center;
}
.rc-builder { display: grid; gap: 7px; }
.rc-or-divider {
  display: flex; align-items: center; gap: 8px; font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold);
  color: var(--fg-accent); letter-spacing: 0.04em;
}
.rc-or-divider::before, .rc-or-divider::after {
  content: ""; flex: 1; height: 1px; background: color-mix(in srgb, var(--fg-accent) 30%, var(--fg-border));
}
.rc-scenario-card {
  display: grid; gap: 7px; padding: 8px 9px; border-radius: 9px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
}
.rc-scenario-card.is-disabled { opacity: 0.62; }
.rc-scenario-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.rc-scenario-toggle { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; flex: none; }
.rc-scenario-toggle input { accent-color: var(--fg-accent); margin: 0; }
.rc-scenario-badge {
  font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text); white-space: nowrap;
}
.rc-name-input {
  flex: 1; min-width: 90px; height: 26px; padding: 0 7px; border-radius: 6px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); color: var(--fg-text);
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); box-sizing: border-box;
}
.rc-del-sc { height: 24px; padding: 0 8px; font-size: var(--fg-fs-xs); }
.rc-cond-list { display: grid; gap: 5px; }
.rc-cond-row {
  display: grid; grid-template-columns: 52px minmax(0, 1fr) 48px 62px 24px; gap: 5px; align-items: center;
}
.rc-pri {
  width: 52px !important; flex: none; text-align: center; padding: 0 2px !important;
  font-weight: var(--fg-w-semibold); color: var(--fg-accent) !important;
}
.acc-pool-box {
  display: grid; gap: 9px;
}
.acc-head-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.acc-head-title-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.acc-head-title { font-size: var(--fg-fs-md); font-weight: var(--fg-w-semibold); color: var(--fg-text); letter-spacing: -0.01em; }
.acc-count {
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 20px; height: 20px; padding: 0 6px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); background: var(--fg-surface-2); border: 1px solid var(--fg-border); color: var(--fg-muted);
}
.acc-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.acc-toolbar .btn { height: 26px; padding: 0 10px; border-radius: 999px; font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); }
.acc-btn-best {
  border-color: color-mix(in srgb, var(--fg-ok) 45%, var(--fg-border)) !important;
  background: color-mix(in srgb, var(--fg-ok) 12%, var(--fg-surface)) !important;
  color: var(--fg-ok) !important;
}
.acc-btn-best:hover:not(:disabled) {
  background: color-mix(in srgb, var(--fg-ok) 18%, var(--fg-surface)) !important;
}
.acc-list { display: grid; gap: 8px; }
.acc-card {
  display: grid; gap: 8px; padding: 9px 10px; border-radius: 10px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
  transition: border-color 140ms ease, background 140ms ease;
}
.acc-card.is-active {
  border-color: color-mix(in srgb, var(--fg-accent) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 4%, var(--fg-surface));
}
.acc-card.is-disabled { opacity: 0.56; }
.acc-card-top {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.acc-ident-wrap { display: flex; align-items: flex-start; gap: 8px; min-width: 0; flex: 1; }
.acc-avatar {
  width: 28px; height: 28px; border-radius: 50%; flex: none;
  display: grid; place-items: center; font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold);
  background: color-mix(in srgb, var(--fg-muted) 18%, var(--fg-surface-2));
  color: var(--fg-muted);
}
.acc-avatar.is-active {
  background: color-mix(in srgb, var(--fg-accent) 85%, #1d4ed8);
  color: #fff;
}
.acc-ident { display: grid; gap: 4px; min-width: 0; flex: 1; }
.acc-title-line { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; min-width: 0; }
.acc-name { font-size: var(--fg-fs-base); font-weight: var(--fg-w-semibold); color: var(--fg-text); overflow-wrap: anywhere; }
.acc-email { font-size: var(--fg-fs-xs); color: var(--fg-subtle); overflow-wrap: anywhere; }
.acc-tags { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.acc-tags .rc-pri { height: 22px; font-size: var(--fg-fs-xs); padding: 0 3px; width: 46px; }
.acc-actions { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; flex: none; }
.acc-active-check {
  width: 24px; height: 24px; border-radius: 7px; display: grid; place-items: center;
  background: color-mix(in srgb, var(--fg-ok) 14%, var(--fg-surface));
  border: 1px solid color-mix(in srgb, var(--fg-ok) 40%, var(--fg-border));
  color: var(--fg-ok);
}
.acc-quota-grid {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px;
}
@media (max-width: 340px) {
  .acc-quota-grid { grid-template-columns: minmax(0, 1fr); }
}
.acc-q-box {
  display: grid; gap: 4px; padding: 7px 8px; border-radius: 8px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); min-width: 0;
}
.acc-q-box.is-reset {
  border: 1px dashed color-mix(in srgb, var(--fg-ok) 58%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 9%, var(--fg-surface));
}
.acc-q-head { display: flex; align-items: center; justify-content: space-between; gap: 4px; font-size: var(--fg-fs-xs); }
.acc-q-title { display: inline-flex; align-items: center; gap: 5px; font-weight: var(--fg-w-semibold); color: var(--fg-text); min-width: 0; white-space: nowrap; }
.acc-q-dot { width: 6px; height: 6px; border-radius: 50%; flex: none; background: var(--fg-ok); }
.acc-q-dot.is-info { background: var(--fg-info); }
.acc-q-dot.is-warn { background: var(--fg-warn); }
.acc-q-dot.is-err { background: var(--fg-err); }
.acc-q-meta { display: inline-flex; align-items: center; gap: 5px; flex: none; font-size: var(--fg-fs-xs); }
.acc-q-cd { color: var(--fg-subtle); }
.acc-q-pct { font-weight: var(--fg-w-semibold); color: var(--fg-ok); }
.acc-q-pct.is-info { color: var(--fg-info); }
.acc-q-pct.is-warn { color: var(--fg-warn); }
.acc-q-pct.is-err { color: var(--fg-err); }
.acc-q-reset-tag { font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-ok); white-space: nowrap; }
.acc-q-bar { height: 4px; border-radius: 999px; background: color-mix(in srgb, var(--fg-muted) 16%, transparent); overflow: hidden; }
.acc-q-fill { height: 100%; border-radius: inherit; background: var(--fg-ok); transition: width 240ms ease; }
.acc-q-fill.is-info { background: var(--fg-info); }
.acc-q-fill.is-warn { background: var(--fg-warn); }
.acc-q-fill.is-err { background: var(--fg-err); }
.acc-q-foot { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.acc-card-foot {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
  font-size: var(--fg-fs-xs); color: var(--fg-subtle);
}
.acc-login-banner {
  display: grid; gap: 8px; padding: 10px 11px; border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--fg-accent) 32%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 6%, var(--fg-surface));
}
.acc-login-top {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.acc-login-title {
  display: inline-flex; align-items: center; gap: 7px;
  font-size: var(--fg-fs-base); font-weight: var(--fg-w-semibold); color: var(--fg-text);
}
.acc-spinner {
  width: 13px; height: 13px; border-radius: 50%; flex: none;
  border: 2px solid color-mix(in srgb, var(--fg-accent) 25%, transparent);
  border-top-color: var(--fg-accent);
  animation: acc-spin 0.8s linear infinite;
}
@keyframes acc-spin { to { transform: rotate(360deg); } }
.acc-login-foot {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
}
.acc-login-hint { font-size: var(--fg-fs-sm); color: var(--fg-muted); line-height: 1.48; }
.acc-login-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.rc-select, .rc-input {
  width: 100%; height: 26px; padding: 0 6px; border-radius: 6px;
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); color: var(--fg-text);
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); box-sizing: border-box;
}
.rc-op { text-align: center; padding: 0 2px; }
.rc-icon-btn { width: 24px; height: 26px; padding: 0; justify-content: center; font-size: var(--fg-fs-base); }
.rc-scenario-foot { display: flex; justify-content: flex-start; }
.rc-scenario-foot .btn { height: 24px; padding: 0 8px; font-size: var(--fg-fs-xs); }
.rc-builder-actions { display: flex; flex-wrap: wrap; gap: 5px; }
.rc-builder-actions .btn { height: 25px; padding: 0 9px; font-size: var(--fg-fs-xs); }
.guard-banner {
  display: flex; align-items: flex-start; gap: 7px; padding: 7px 9px; border-radius: 8px;
  font-size: var(--fg-fs-sm); line-height: 1.5;
  border: 1px solid color-mix(in srgb, var(--fg-warn) 42%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 10%, var(--fg-surface));
  color: var(--fg-text);
}
.guard-banner.is-paused {
  border-color: color-mix(in srgb, var(--fg-err) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 10%, var(--fg-surface));
}
.credit-error-box {
  padding: 7px 9px; border-radius: 8px; font-size: var(--fg-fs-sm); line-height: 1.5;
  border: 1px solid color-mix(in srgb, var(--fg-err) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-err) 8%, var(--fg-surface));
  color: var(--fg-err); overflow-wrap: anywhere;
}
.credit-hint-box {
  padding: 6px 8px; border-radius: 7px; font-size: var(--fg-fs-sm); line-height: 1.5;
  border: 1px solid var(--fg-border); background: var(--fg-surface); color: var(--fg-muted);
}
.tibo-says-pill {
  display: inline-flex; align-items: center; gap: 5px;
  height: 24px; padding: 0 9px; border-radius: 999px;
  border: 1px dashed var(--fg-border-strong); background: var(--fg-surface-2);
  color: var(--fg-muted); font-family: var(--fg-sans); font-size: var(--fg-fs-xs); font-weight: var(--fg-w-medium);
  cursor: pointer; transition: border-color 140ms ease, background 140ms ease, color 140ms ease;
  white-space: nowrap;
}
.tibo-says-pill:hover { border-color: var(--fg-accent); color: var(--fg-text); }
.tibo-says-pill.is-live {
  border-style: solid;
  border-color: color-mix(in srgb, var(--fg-ok) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 13%, var(--fg-surface));
  color: var(--fg-ok);
}
.tibo-says-pill.is-signal {
  border-style: solid;
  border-color: color-mix(in srgb, var(--fg-warn) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 13%, var(--fg-surface));
  color: var(--fg-warn);
}
.tibo-says-pill.is-quiet {
  border-style: solid;
  border-color: var(--fg-border);
  background: var(--fg-surface);
  color: var(--fg-muted);
}
.tibo-says-dot {
  width: 6px; height: 6px; border-radius: 50%; background: currentColor;
  animation: fg-pulse 1.5s ease-in-out infinite;
}
.tibo-insight-card {
  display: grid; gap: 8px; padding: 9px 10px; border-radius: 9px;
  border: 1px solid var(--fg-border); background: var(--fg-surface);
}
.tibo-insight-row { display: grid; gap: 3px; }
.tibo-insight-k { font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-subtle); }
.tibo-insight-v { font-size: var(--fg-fs-sm); line-height: 1.5; color: var(--fg-muted); }
.tibo-insight-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(195px, 1fr)); gap: 8px;
  padding-top: 7px; border-top: 1px solid var(--fg-border);
}
.tibo-insight-stat {
  display: grid; align-content: start; gap: 4px; min-width: 0;
  padding: 7px 8px; border-radius: 7px;
  border: 1px solid color-mix(in srgb, var(--fg-border) 78%, transparent);
  background: color-mix(in srgb, var(--fg-surface-2) 45%, transparent);
}
.tibo-insight-advisory { grid-column: 1 / -1; }
.tibo-insight-history { grid-column: 1 / -1; }
.tibo-tl-strip {
  display: grid; gap: 6px; padding: 8px 10px 6px; border-radius: 8px;
  border: 1px solid color-mix(in srgb, var(--fg-border) 82%, transparent);
  background: color-mix(in srgb, var(--fg-surface-2) 48%, var(--fg-surface));
}
.tibo-tl-strip.is-compact { margin-top: 0; }
.tibo-tl-head {
  display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
}
.tibo-tl-head-l { display: inline-flex; align-items: center; gap: 6px; min-width: 0; }
.tibo-tl-title { font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-muted); }
.tibo-tl-count {
  display: inline-flex; align-items: center; height: 18px; padding: 0 6px; border-radius: 999px;
  font-size: 10.5px; font-weight: var(--fg-w-semibold);
  border: 1px solid var(--fg-border); background: var(--fg-surface); color: var(--fg-subtle);
}
.tibo-tl-legend { display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.tibo-tl-leg {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 10.5px; color: var(--fg-subtle);
}
.tibo-tl-leg .tibo-tl-dot { width: 7px; height: 7px; position: static; transform: none; box-shadow: none; }
.tibo-tl-track {
  position: relative; height: 50px; margin: 2px 0 0; min-width: 0;
}
.tibo-tl-seg {
  position: absolute; top: 14px; height: 1px; pointer-events: none;
}
.tibo-tl-line {
  display: block; width: 100%; height: 2px; border-radius: 2px;
  background: color-mix(in srgb, var(--fg-border-strong) 78%, transparent);
}
.tibo-tl-seg.is-trailing .tibo-tl-line {
  height: 0; border-top: 1.5px dashed color-mix(in srgb, var(--fg-subtle) 55%, transparent); background: transparent;
}
.tibo-tl-gap {
  position: absolute; left: 50%; top: -15px; transform: translateX(-50%);
  padding: 0 4px; border-radius: 4px; font-size: 10px; line-height: 14px;
  color: var(--fg-subtle); background: color-mix(in srgb, var(--fg-surface) 92%, transparent);
  white-space: nowrap;
}
.tibo-tl-node {
  position: absolute; top: 8px; transform: translateX(-50%);
  display: flex; flex-direction: column; align-items: center; gap: 4px;
  padding: 2px 3px; border: 0; background: transparent; font: inherit; color: inherit;
  appearance: none; -webkit-appearance: none;
  cursor: pointer; touch-action: manipulation; -webkit-tap-highlight-color: transparent;
}
.tibo-tl-node:focus-visible { outline: none; }
.tibo-tl-node:focus-visible .tibo-tl-dot,
.tibo-tl-node.is-tip-open .tibo-tl-dot,
.tibo-tl-node:active .tibo-tl-dot {
  transform: scale(1.22);
  box-shadow: 0 0 0 2.5px color-mix(in srgb, var(--fg-accent) 42%, transparent);
}
@media (hover: hover) {
  .tibo-tl-node:hover .tibo-tl-dot {
    transform: scale(1.22);
    box-shadow: 0 0 0 2.5px color-mix(in srgb, var(--fg-accent) 42%, transparent);
  }
}
.tibo-tl-dot {
  width: 10px; height: 10px; border-radius: 50%; display: inline-block; flex: none;
  border: 2px solid var(--fg-surface);
  background: var(--fg-accent);
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--fg-accent) 45%, transparent);
}
.tibo-tl-node.is-official .tibo-tl-dot, .tibo-tl-dot.is-official {
  background: var(--fg-accent);
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--fg-accent) 50%, transparent);
}
.tibo-tl-node.is-estimated .tibo-tl-dot, .tibo-tl-dot.is-estimated {
  background: color-mix(in srgb, var(--fg-accent) 72%, var(--fg-surface));
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--fg-accent) 45%, transparent);
}
.tibo-tl-node.is-silent .tibo-tl-dot, .tibo-tl-dot.is-silent {
  background: var(--fg-ok);
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--fg-ok) 50%, transparent);
}
.tibo-tl-node.is-plan .tibo-tl-dot, .tibo-tl-dot.is-plan {
  background: var(--fg-warn);
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--fg-warn) 55%, transparent);
}
.tibo-tl-node.is-now .tibo-tl-dot {
  width: 8px; height: 8px; margin-top: 1px;
  background: var(--fg-surface); border: 2px solid var(--fg-subtle); box-shadow: none;
}
.tibo-tl-tick {
  display: flex; flex-direction: column; align-items: center;
  font-size: 10px; line-height: 1.15; color: var(--fg-muted); white-space: nowrap;
}
.tibo-tl-node.is-now .tibo-tl-tick { color: var(--fg-subtle); }
.tibo-tl-time { color: var(--fg-subtle); font-size: 9.5px; }
.tibo-tl-empty { font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.tibo-hist-list {
  margin: 2px 0 0; padding: 0; list-style: none; display: grid; gap: 6px;
}
.tibo-hist-item {
  display: grid; gap: 3px; padding: 6px 8px; border-radius: 6px;
  border: 1px solid color-mix(in srgb, var(--fg-border) 72%, transparent);
  background: var(--fg-surface);
}
.tibo-hist-top {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
}
.tibo-hist-tag {
  display: inline-flex; align-items: center; height: 18px; padding: 0 6px; border-radius: 999px;
  font-size: 10.5px; font-weight: var(--fg-w-semibold);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); color: var(--fg-muted);
}
.tibo-hist-tag.is-official {
  border-color: color-mix(in srgb, var(--fg-accent) 50%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 11%, var(--fg-surface)); color: var(--fg-accent);
}
.tibo-hist-tag.is-estimated {
  border-color: color-mix(in srgb, var(--fg-accent) 38%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 7%, var(--fg-surface)); color: var(--fg-accent);
}
.tibo-hist-tag.is-silent {
  border-color: color-mix(in srgb, var(--fg-ok) 50%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 11%, var(--fg-surface)); color: var(--fg-ok);
}
.tibo-hist-time { font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.tibo-hist-age { font-size: var(--fg-fs-xs); color: var(--fg-subtle); }
.tibo-hist-gap {
  margin-left: auto; font-size: 10.5px; padding: 0 6px; height: 18px; line-height: 16px;
  border-radius: 999px; border: 1px solid var(--fg-border);
  background: var(--fg-surface-2); color: var(--fg-muted);
}
.tibo-hist-sub {
  display: flex; align-items: baseline; justify-content: space-between; gap: 6px; flex-wrap: wrap;
  font-size: var(--fg-fs-xs); color: var(--fg-muted); line-height: 1.45; overflow-wrap: anywhere;
}
.tibo-adv-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
.tibo-adv-pill {
  display: inline-flex; align-items: center; height: 20px; padding: 0 7px; border-radius: 999px;
  font-size: var(--fg-fs-xs); font-weight: var(--fg-w-semibold);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2); color: var(--fg-muted);
}
.tibo-adv-pill.is-confirmed {
  border-color: color-mix(in srgb, var(--fg-ok) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-ok) 13%, var(--fg-surface)); color: var(--fg-ok);
}
.tibo-adv-pill.is-signal {
  border-color: color-mix(in srgb, var(--fg-warn) 55%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-warn) 13%, var(--fg-surface)); color: var(--fg-warn);
}
.tibo-adv-pill.is-low {
  border-color: color-mix(in srgb, var(--fg-accent) 45%, var(--fg-border));
  background: color-mix(in srgb, var(--fg-accent) 10%, var(--fg-surface)); color: var(--fg-accent);
}
.tibo-adv-factors {
  margin: 2px 0; padding-left: 16px; display: grid; gap: 2px;
  font-size: var(--fg-fs-xs); line-height: 1.45; color: var(--fg-text);
}
.tibo-adv-factors li { display: list-item; }
.tibo-insight-val { font-size: var(--fg-fs-sm); font-weight: var(--fg-w-semibold); color: var(--fg-text); line-height: 1.45; overflow-wrap: anywhere; }
.tibo-insight-sub { font-size: var(--fg-fs-xs); color: var(--fg-subtle); line-height: 1.45; }
.tibo-link-btn {
  display: inline-flex; align-items: center; gap: 4px; width: fit-content;
  padding: 0; border: 0; background: transparent; color: var(--fg-accent);
  font-family: var(--fg-sans); font-size: var(--fg-fs-sm); font-weight: var(--fg-w-medium); cursor: pointer;
}
.tibo-link-btn:hover { text-decoration: underline; }
.fg-confirm-dialog {
  padding: 0; border: 0; background: transparent; color: var(--fg-text);
  max-width: min(380px, calc(100vw - 24px)); width: 100%;
  margin: auto; overflow: visible;
}
.fg-confirm-dialog::backdrop {
  background: rgba(15, 23, 42, 0.45);
  backdrop-filter: blur(4px);
}
.fg-confirm-card {
  display: grid; gap: 11px; padding: 15px 16px; border-radius: 13px;
  background: var(--fg-surface); border: 1px solid var(--fg-border-strong);
  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.28);
  font-family: var(--fg-sans);
}
.fg-confirm-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.fg-confirm-title { margin: 0; font-size: 13.5px; font-weight: 650; color: var(--fg-text); }
.fg-confirm-close {
  width: 24px; height: 24px; border: 0; border-radius: 7px;
  background: transparent; color: var(--fg-subtle); font-size: 16px; line-height: 1;
  cursor: pointer; display: grid; place-items: center;
}
.fg-confirm-close:hover { background: var(--fg-surface-2); color: var(--fg-text); }
.fg-confirm-msg { margin: 0; font-size: 12px; line-height: 1.55; color: var(--fg-muted); overflow-wrap: anywhere; }
.fg-confirm-foot { display: flex; justify-content: flex-end; gap: 7px; padding-top: 4px; }
.codex-acc-compact-quota {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  padding: 6px 9px; border-radius: var(--fg-radius-sm);
  border: 1px solid var(--fg-border); background: var(--fg-surface-2);
  font-size: var(--fg-fs-xs); color: var(--fg-muted);
}
.codex-acc-q-item { display: inline-flex; align-items: baseline; gap: 4px; white-space: nowrap; }
.codex-acc-q-k { color: var(--fg-subtle); font-weight: var(--fg-w-medium); text-transform: uppercase; }
.codex-acc-q-v { font-weight: var(--fg-w-semibold); color: var(--fg-text); }
.codex-acc-q-v.is-ok { color: var(--fg-ok); }
.codex-acc-q-v.is-warn { color: var(--fg-warn); }
.codex-acc-q-v.is-err { color: var(--fg-err); }
.codex-acc-q-cd { color: var(--fg-subtle); }
.codex-acc-q-sep { color: var(--fg-border-strong); }
.codex-quota-jump { height: 24px; padding: 0 9px; font-size: var(--fg-fs-xs); }
`;
