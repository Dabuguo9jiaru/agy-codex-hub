export type CollaborationIntensityLike = "light" | "standard" | "strict";
export type AutonomyLevelLike = "autopilot" | "checkpoint" | "copilot";
export type ExecutionEngineLike = string;
export type QuotaElasticityLike = { enabled?: boolean; mode?: "balanced" | "conservative" | "aggressive" };

export type ConfigSyncSnapshot = {
  codex_enabled: boolean;
  execution_engine: ExecutionEngineLike;
  stage_bindings_key: string;
  default_profile: string;
  collaboration_intensity: CollaborationIntensityLike;
  default_autonomy: AutonomyLevelLike;
  quota_elasticity_key: string;
  orchestration_note: string;
};

export type PendingConfigSyncState = {
  sessionKey: string;
  baseline: ConfigSyncSnapshot;
} | null;

export type ContextAttachReason =
  | "temp_override"
  | "pending_config"
  | "quota_alert";

export type ContextSyncDecision =
  | { kind: "skip_stale" }
  | { kind: "empty" }
  | { kind: "attach"; reason: ContextAttachReason; key: string };

export type ModelContextTextBlock = {
  type: "text";
  text: string;
  _meta: { "com.google.antigravity/ui": { label: string } };
};

export type ProfileCreatorDraftState = {
  sessionKey: string | null;
} | null;

export type AgentCreatorDraftState = {
  sessionKey: string | null;
} | null;

export type ComposeModelContextInput = {
  systemDecision: ContextSyncDecision;
  systemBlock: { reason: ContextAttachReason; label: string; text: string } | null;
  profileCreatorDraft: ProfileCreatorDraftState;
  currentSessionKey: string | null;
  profileCreatorBlock: { label: string; text: string } | null;
  agentCreatorDraft?: AgentCreatorDraftState;
  agentCreatorBlock?: { label: string; text: string } | null;
};

export type ComposedModelContextResult =
  | { kind: "skip_stale" }
  | { kind: "sync"; blocks: ModelContextTextBlock[]; sig: string; key: string };

export type ContextSyncPrefsLike = {
  session_key?: string | null;
  has_session_override?: boolean;
  codex_enabled: boolean;
  execution_engine?: ExecutionEngineLike;
  stage_bindings?: Record<string, { engine_id?: string; model?: string; reasoning_effort?: string } | null | undefined>;
  global_codex_enabled?: boolean;
  session_override_keys?: string[];
  default_profile?: string;
  collaboration_intensity?: CollaborationIntensityLike;
  default_autonomy?: AutonomyLevelLike;
  quota_elasticity?: QuotaElasticityLike;
  orchestration_note?: string;
};

export type DecideModelContextInput = {
  hostBoundSessionKey: string | null;
  prefs: ContextSyncPrefsLike;
  pendingConfigSync: PendingConfigSyncState;
  hasAgyAlert: boolean;
  hasCodexGuardPaused: boolean;
  hasQuotaDecisions: boolean;
  codexQuotaUnavailable?: boolean;
};

export type CodexQuotaAvailabilityInput = {
  quota?: {
    available?: boolean;
    mode?: string | null;
    account_id?: string | null;
    ordinary_usage_allowed?: boolean | null;
    fetched_at?: number | null;
    primary?: { remaining_percent?: number | null; resets_at?: number | null } | null;
    secondary?: { remaining_percent?: number | null; resets_at?: number | null } | null;
    quota_guard?: {
      paused?: boolean;
      can_rotate?: boolean;
      next_available_account?: string | null;
      resets_at?: number | null;
    } | null;
  } | null;
  pool?: {
    accounts?: Array<{
      id: string;
      enabled?: boolean;
      is_active?: boolean;
      primary_remaining_percent?: number | null;
      secondary_remaining_percent?: number | null;
      resets_at?: number | null;
      secondary_resets_at?: number | null;
      last_checked_at?: number | null;
    }>;
  } | null;
  thresholdPct?: number;
  nowSec?: number;
};

function isQuotaResetWindowActive(resetsAt: number | null | undefined, nowSec: number): boolean {
  if (typeof resetsAt === "number" && Number.isFinite(resetsAt) && resetsAt > 0) {
    return resetsAt > nowSec;
  }
  return true;
}

function isQuotaSnapshotKnownExhausted(
  p5h: number | null | undefined,
  p7d: number | null | undefined,
  resets5h: number | null | undefined,
  resets7d: number | null | undefined,
  ordinaryAllowed: boolean | null | undefined,
  thresholdPct: number,
  nowSec: number,
): boolean {
  if (ordinaryAllowed === false && isQuotaResetWindowActive(resets7d ?? resets5h, nowSec)) {
    return true;
  }
  if (typeof p7d === "number" && Number.isFinite(p7d) && p7d <= 0 && isQuotaResetWindowActive(resets7d, nowSec)) {
    return true;
  }
  if (
    typeof p5h === "number" &&
    Number.isFinite(p5h) &&
    p5h <= thresholdPct &&
    isQuotaResetWindowActive(resets5h, nowSec)
  ) {
    return true;
  }
  return false;
}

/**
 * Returns true ONLY when positive, non-stale quota data shows that every enabled
 * Codex account currently has no usable quota (and no healthy standby exists).
 * Adding a new account (unchecked or with remaining quota) or passing the reset
 * window immediately returns false so Codex configuration becomes available again.
 */
export function isCodexQuotaKnownUnavailable(input: CodexQuotaAvailabilityInput): boolean {
  const quota = input.quota;
  if (quota?.mode === "api_key") return false;
  const thresholdPct = Number.isFinite(Number(input.thresholdPct)) ? Number(input.thresholdPct) : 5;
  const nowSec = typeof input.nowSec === "number" && Number.isFinite(input.nowSec) ? input.nowSec : Date.now() / 1000;
  const guard = quota?.quota_guard;
  const guardPausedNoStandby = Boolean(
    guard?.paused &&
      !guard?.can_rotate &&
      !guard?.next_available_account &&
      isQuotaResetWindowActive(guard?.resets_at, nowSec),
  );

  const enabledAccounts = (input.pool?.accounts || []).filter((acc) => acc.enabled !== false);
  if (enabledAccounts.length > 0) {
    for (const acc of enabledAccounts) {
      const matchedLive = Boolean(
        acc.is_active && quota?.available && (!quota.account_id || quota.account_id === acc.id),
      );
      if (acc.is_active && guardPausedNoStandby) {
        continue;
      }
      const p5h = matchedLive ? quota?.primary?.remaining_percent : acc.primary_remaining_percent;
      const p7d = matchedLive ? quota?.secondary?.remaining_percent : acc.secondary_remaining_percent;
      const r5h = matchedLive ? quota?.primary?.resets_at : acc.resets_at;
      const r7d = matchedLive ? quota?.secondary?.resets_at : acc.secondary_resets_at;
      const ordinary = matchedLive ? quota?.ordinary_usage_allowed : undefined;
      if (!isQuotaSnapshotKnownExhausted(p5h, p7d, r5h, r7d, ordinary, thresholdPct, nowSec)) {
        return false;
      }
    }
    return true;
  }

  if (guardPausedNoStandby) return true;
  if (quota?.available) {
    if (guard?.can_rotate || guard?.next_available_account) return false;
    return isQuotaSnapshotKnownExhausted(
      quota.primary?.remaining_percent,
      quota.secondary?.remaining_percent,
      quota.primary?.resets_at,
      quota.secondary?.resets_at,
      quota.ordinary_usage_allowed,
      thresholdPct,
      nowSec,
    );
  }
  return false;
}

function normIntensity(raw: unknown): CollaborationIntensityLike {
  if (raw === "light") return "light";
  if (raw === "strict") return "strict";
  return "standard";
}

function normAutonomy(raw: unknown): AutonomyLevelLike {
  if (raw === "autopilot") return "autopilot";
  if (raw === "copilot") return "copilot";
  return "checkpoint";
}

function normProfile(raw: unknown): string {
  const s = typeof raw === "string" ? raw.trim() : "";
  return s || "auto";
}

function normElasticityKey(raw: QuotaElasticityLike | undefined): string {
  const enabled = raw?.enabled === true;
  const mode = raw?.mode === "conservative" ? "conservative" : raw?.mode === "aggressive" ? "aggressive" : "balanced";
  return `${enabled ? "on" : "off"}:${mode}`;
}

const ENGINE_ID_PATTERN = /^[a-z0-9][a-z0-9_-]{0,47}$/;

function normEngine(raw: unknown): ExecutionEngineLike {
  if (typeof raw !== "string") return "codex";
  const cleaned = raw.trim().toLowerCase();
  return ENGINE_ID_PATTERN.test(cleaned) ? cleaned : "codex";
}

function normStageBindingsKey(raw: unknown): string {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return "";
  const obj = raw as Record<string, unknown>;
  const parts: string[] = [];
  for (const stg of ["plan", "execute", "review"]) {
    const val = obj[stg];
    if (!val || typeof val !== "object" || Array.isArray(val)) continue;
    const item = val as Record<string, unknown>;
    const eid = typeof item.engine_id === "string" && ENGINE_ID_PATTERN.test(item.engine_id.trim().toLowerCase())
      ? item.engine_id.trim().toLowerCase()
      : "";
    const model = typeof item.model === "string" ? item.model.trim() : "";
    const eff = typeof item.reasoning_effort === "string" ? item.reasoning_effort.trim().toLowerCase() : "";
    if (eid || model || eff) parts.push(`${stg}:${eid}|${model}|${eff}`);
  }
  return parts.join(";");
}

export function captureConfigSyncSnapshot(prefs: ContextSyncPrefsLike): ConfigSyncSnapshot {
  return {
    codex_enabled: Boolean(prefs.codex_enabled),
    execution_engine: normEngine(prefs.execution_engine),
    stage_bindings_key: normStageBindingsKey(prefs.stage_bindings),
    default_profile: normProfile(prefs.default_profile),
    collaboration_intensity: normIntensity(prefs.collaboration_intensity),
    default_autonomy: normAutonomy(prefs.default_autonomy),
    quota_elasticity_key: normElasticityKey(prefs.quota_elasticity),
    orchestration_note: (prefs.orchestration_note || "").trim(),
  };
}

export function needsConfigSyncNotice(
  baseline: ConfigSyncSnapshot,
  current: ContextSyncPrefsLike,
): boolean {
  if (Boolean(current.codex_enabled) !== baseline.codex_enabled) return true;
  if (!current.codex_enabled) return false;
  if (normEngine(current.execution_engine) !== baseline.execution_engine) return true;
  if (normStageBindingsKey(current.stage_bindings) !== baseline.stage_bindings_key) return true;
  if (normProfile(current.default_profile) !== baseline.default_profile) return true;
  if (normIntensity(current.collaboration_intensity) !== baseline.collaboration_intensity) return true;
  if (normAutonomy(current.default_autonomy) !== baseline.default_autonomy) return true;
  if (normElasticityKey(current.quota_elasticity) !== baseline.quota_elasticity_key) return true;
  if ((current.orchestration_note || "").trim() !== baseline.orchestration_note) return true;
  return false;
}

export function updatePendingConfigSync(
  existing: PendingConfigSyncState,
  sessionKey: string | null,
  prevSnapshot: ConfigSyncSnapshot,
  nextPrefs: ContextSyncPrefsLike,
): PendingConfigSyncState {
  if (!sessionKey || sessionKey.startsWith("conv-")) {
    return null;
  }
  const baseline = existing?.sessionKey === sessionKey ? existing.baseline : prevSnapshot;
  if (needsConfigSyncNotice(baseline, nextPrefs)) {
    return { sessionKey, baseline };
  }
  return null;
}

export type SidebarAutoEnableInput = {
  alreadyAttempted: boolean;
  isHotReload: boolean;
  hasPendingToolInput: boolean;
  userManuallyToggled: boolean;
  inFlightSave: boolean;
  codexQuotaUnavailable: boolean;
  hostBoundSessionKey: string | null;
  prefsLoaded: boolean;
  prefs: Pick<
    ContextSyncPrefsLike,
    "session_key" | "codex_enabled" | "has_session_override" | "global_codex_enabled" | "session_override_keys"
  >;
};

export type SidebarAutoEnableDecision =
  | { kind: "skip" }
  | { kind: "enable_temp" }
  | { kind: "enable_bound"; sessionKey: string; forceContextNotice: boolean };

/**
 * Pure policy for automatically enabling Codex collaboration for the current
 * conversation when the user opens the AGY-Codex Status sidebar:
 * - Gated by the Dashboard global Codex switch (`global_codex_enabled`):
 *   - Global OFF -> view-only on sidebar open (`skip`); user toggles manually or uses `/codex`.
 *   - Global ON  -> auto-enables and attaches session context once per fresh sidebar open.
 * - Never runs on hot reload, after a manual toggle, while `/codex` tool input is
 *   already activating the pane, or when Codex quota is known unavailable.
 * - Unbound sidebar (`hostBoundSessionKey === null`): creates a temporary `conv-*`
 *   session override (`codex_enabled=true`) so `app.updateModelContext` attaches
 *   the session config pill before the user sends a message.
 * - Bound permanent session following global (`!has_session_override`): materializes
 *   the session override and forces a one-time context notice.
 * - Bound permanent session with an explicit session override (either ON or user-disabled
 *   OFF): preserves that explicit per-conversation choice (`skip`).
 */
export function decideSidebarAutoEnableOnOpen(
  input: SidebarAutoEnableInput,
): SidebarAutoEnableDecision {
  if (
    input.alreadyAttempted ||
    input.isHotReload ||
    input.hasPendingToolInput ||
    input.userManuallyToggled ||
    input.inFlightSave ||
    input.codexQuotaUnavailable ||
    !input.prefsLoaded
  ) {
    return { kind: "skip" };
  }
  const globalEnabled =
    input.prefs.global_codex_enabled !== undefined
      ? Boolean(input.prefs.global_codex_enabled)
      : Boolean(input.prefs.codex_enabled);
  if (!globalEnabled) {
    return { kind: "skip" };
  }
  const key = input.hostBoundSessionKey;
  if (!key) {
    return { kind: "enable_temp" };
  }
  if (input.prefs.session_key !== undefined && input.prefs.session_key !== key) {
    return { kind: "skip" };
  }
  const hasExplicitCodexOverride = Array.isArray(input.prefs.session_override_keys)
    ? input.prefs.session_override_keys.includes("codex_enabled")
    : Boolean(input.prefs.has_session_override);
  if (hasExplicitCodexOverride) {
    return { kind: "skip" };
  }
  return {
    kind: "enable_bound",
    sessionKey: key,
    forceContextNotice: Boolean(input.prefs.codex_enabled),
  };
}

export function decideModelContextAction(input: DecideModelContextInput): ContextSyncDecision {
  const key = input.hostBoundSessionKey;
  const codexUnavailable = Boolean(input.codexQuotaUnavailable);
  if (key) {
    const isTempKey = key.startsWith("conv-");
    if (input.prefs.session_key !== key) {
      return { kind: "skip_stale" };
    }
    if (codexUnavailable) {
      return input.hasAgyAlert ? { kind: "attach", reason: "quota_alert", key } : { kind: "empty" };
    }
    const tempNeedsMigration =
      isTempKey &&
      input.prefs.has_session_override &&
      (input.prefs.codex_enabled || input.prefs.global_codex_enabled === true);
    if (tempNeedsMigration) {
      return { kind: "attach", reason: "temp_override", key };
    }
    if (
      !isTempKey &&
      input.pendingConfigSync &&
      input.pendingConfigSync.sessionKey === key &&
      needsConfigSyncNotice(input.pendingConfigSync.baseline, input.prefs)
    ) {
      return { kind: "attach", reason: "pending_config", key };
    }
    if (
      input.hasAgyAlert ||
      (input.prefs.codex_enabled && input.hasCodexGuardPaused) ||
      input.hasQuotaDecisions
    ) {
      return { kind: "attach", reason: "quota_alert", key };
    }
    return { kind: "empty" };
  }

  if (input.hasAgyAlert) {
    return { kind: "attach", reason: "quota_alert", key: "" };
  }
  return { kind: "empty" };
}

export const PROFILE_CREATOR_SLASH_COMMAND = "/codex-profile";
export const AGENT_CREATOR_SLASH_COMMAND = "/codex-agent";

export function isProfileCreatorDraftActive(
  draft: ProfileCreatorDraftState,
  currentSessionKey: string | null,
): boolean {
  if (!draft) return false;
  if (draft.sessionKey === null) {
    return currentSessionKey === null;
  }
  return draft.sessionKey === currentSessionKey;
}

export function isAgentCreatorDraftActive(
  draft: AgentCreatorDraftState | undefined,
  currentSessionKey: string | null,
): boolean {
  return isProfileCreatorDraftActive(draft ?? null, currentSessionKey);
}

/**
 * Pure single-source composer for Antigravity `app.updateModelContext` blocks.
 *
 * Combines the transient system pill (Session / Quota Alert) and optional
 * `/codex-profile` & `/codex-agent` draft pills into one ordered payload so
 * background telemetry refreshes never clobber the user's attached pill.
 */
export function composeModelContextBlocks(input: ComposeModelContextInput): ComposedModelContextResult {
  const draftActive = Boolean(
    isProfileCreatorDraftActive(input.profileCreatorDraft, input.currentSessionKey) &&
      input.profileCreatorBlock &&
      input.profileCreatorBlock.text.trim(),
  );
  const agentDraftActive = Boolean(
    isAgentCreatorDraftActive(input.agentCreatorDraft, input.currentSessionKey) &&
      input.agentCreatorBlock &&
      input.agentCreatorBlock.text.trim(),
  );
  if (input.systemDecision.kind === "skip_stale" && !draftActive && !agentDraftActive) {
    return { kind: "skip_stale" };
  }

  const blocks: ModelContextTextBlock[] = [];
  const sigParts: string[] = [];
  let key = "";

  if (
    input.systemDecision.kind === "attach" &&
    input.systemBlock &&
    input.systemBlock.text.trim()
  ) {
    blocks.push({
      type: "text",
      text: input.systemBlock.text,
      _meta: { "com.google.antigravity/ui": { label: input.systemBlock.label } },
    });
    sigParts.push(`sys:${input.systemBlock.reason}:${input.systemBlock.label}:${input.systemBlock.text}`);
    key = input.systemDecision.key;
  }

  if (draftActive && input.profileCreatorBlock) {
    blocks.push({
      type: "text",
      text: input.profileCreatorBlock.text,
      _meta: { "com.google.antigravity/ui": { label: input.profileCreatorBlock.label } },
    });
    sigParts.push(`prof:${input.profileCreatorBlock.label}:${input.profileCreatorBlock.text}`);
    if (!key && input.currentSessionKey) {
      key = input.currentSessionKey;
    }
  }

  if (agentDraftActive && input.agentCreatorBlock) {
    blocks.push({
      type: "text",
      text: input.agentCreatorBlock.text,
      _meta: { "com.google.antigravity/ui": { label: input.agentCreatorBlock.label } },
    });
    sigParts.push(`agent:${input.agentCreatorBlock.label}:${input.agentCreatorBlock.text}`);
    if (!key && input.currentSessionKey) {
      key = input.currentSessionKey;
    }
  }

  return {
    kind: "sync",
    blocks,
    sig: sigParts.length > 0 ? sigParts.join("\n---\n") : "empty",
    key,
  };
}

export type SidebarActivationEvent = {
  seq: number;
  session_key: string;
  codex_enabled: boolean;
  at: number;
  at_ms?: number;
};

export type SidebarActivationSyncInput = {
  activation: SidebarActivationEvent | null | undefined;
  lastSeenSeq: number;
  initialized: boolean;
  hostContextSessionKey: string | null;
  hostBoundSessionKey: string | null;
  pageBootMs?: number;
};

export type SidebarActivationSyncDecision =
  | { kind: "ignore"; nextSeenSeq: number }
  | {
      kind: "apply";
      nextSeenSeq: number;
      sessionKey: string;
      codexEnabled: boolean;
      switchToSessionView: boolean;
    };

export function normalizeSidebarActivation(raw: unknown): SidebarActivationEvent | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const seq = obj.seq;
  const key = typeof obj.session_key === "string" ? obj.session_key.trim() : "";
  const enabled = obj.codex_enabled;
  const at = obj.at;
  if (
    typeof seq !== "number" ||
    !Number.isInteger(seq) ||
    seq <= 0 ||
    !key ||
    key.startsWith("conv-") ||
    typeof enabled !== "boolean" ||
    typeof at !== "number" ||
    !Number.isFinite(at) ||
    at <= 0
  ) {
    return null;
  }
  const rawAtMs = obj.at_ms;
  const atMs =
    typeof rawAtMs === "number" && Number.isFinite(rawAtMs) && rawAtMs > 0
      ? Math.floor(rawAtMs)
      : Math.round(at * 1000);
  return { seq, session_key: key, codex_enabled: enabled, at: Math.floor(at), at_ms: atMs };
}

export function decideSidebarActivationSync(
  input: SidebarActivationSyncInput,
): SidebarActivationSyncDecision {
  const seen = Number.isInteger(input.lastSeenSeq) && input.lastSeenSeq > 0 ? input.lastSeenSeq : 0;
  const act = normalizeSidebarActivation(input.activation);
  if (!act || act.seq <= seen) {
    return { kind: "ignore", nextSeenSeq: seen };
  }
  const nextSeenSeq = act.seq;

  // Never override a different conversation explicitly confirmed by hostContext.
  if (input.hostContextSessionKey && input.hostContextSessionKey !== act.session_key) {
    return { kind: "ignore", nextSeenSeq };
  }

  const hasBootBoundary =
    typeof input.pageBootMs === "number" && Number.isFinite(input.pageBootMs) && input.pageBootMs > 0;
  const actMs = typeof act.at_ms === "number" && Number.isFinite(act.at_ms) && act.at_ms > 0 ? act.at_ms : act.at * 1000;
  const isPostBoot = hasBootBoundary && actMs >= (input.pageBootMs as number);
  const bound = input.hostBoundSessionKey;
  const isUnboundOrTemp = !bound || bound.startsWith("conv-");

  if (!input.initialized) {
    if (bound === act.session_key) {
      return {
        kind: "apply",
        nextSeenSeq,
        sessionKey: act.session_key,
        codexEnabled: act.codex_enabled,
        switchToSessionView: Boolean(act.codex_enabled && isPostBoot),
      };
    }
    // Strict B1: never restore pre-reload activations on cold boot; only accept /codex fired after this sidebar loaded.
    if (isUnboundOrTemp && act.codex_enabled && isPostBoot) {
      return {
        kind: "apply",
        nextSeenSeq,
        sessionKey: act.session_key,
        codexEnabled: true,
        switchToSessionView: true,
      };
    }
    return { kind: "ignore", nextSeenSeq };
  }

  // Live update observed while sidebar is already open:
  if (act.codex_enabled) {
    return {
      kind: "apply",
      nextSeenSeq,
      sessionKey: act.session_key,
      codexEnabled: true,
      switchToSessionView: true,
    };
  }
  if (isUnboundOrTemp || bound === act.session_key) {
    return {
      kind: "apply",
      nextSeenSeq,
      sessionKey: act.session_key,
      codexEnabled: false,
      switchToSessionView: false,
    };
  }
  return { kind: "ignore", nextSeenSeq };
}

export type SidebarSyncEvent = {
  seq: number;
  session_key: string;
  at: number;
};

export type SidebarStatusSyncInput = {
  sync: SidebarSyncEvent | null | undefined;
  lastSeenSeq: number;
  initialized: boolean;
  hostContextSessionKey: string | null;
  hostBoundSessionKey: string | null;
};

export type SidebarStatusSyncDecision =
  | { kind: "ignore"; nextSeenSeq: number }
  | { kind: "bind"; nextSeenSeq: number; sessionKey: string }
  | { kind: "refresh"; nextSeenSeq: number; sessionKey: string };

export function normalizeSidebarSync(raw: unknown): SidebarSyncEvent | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const seq = obj.seq;
  const key = typeof obj.session_key === "string" ? obj.session_key.trim() : "";
  const at = obj.at;
  if (
    typeof seq !== "number" ||
    !Number.isInteger(seq) ||
    seq <= 0 ||
    !key ||
    key.startsWith("conv-") ||
    typeof at !== "number" ||
    !Number.isFinite(at) ||
    at <= 0
  ) {
    return null;
  }
  return { seq, session_key: key, at: Math.floor(at) };
}

/**
 * Reconciles a plain `agy-codex-open-status(session_key=...)` sync event (`last_sync`).
 *
 * Strict isolation guarantees:
 * - Cold boot (`initialized === false`) only establishes a seq baseline (never leaks stale
 *   syncs from another conversation).
 * - Never overrides a conflicting `hostContextSessionKey`.
 * - Never hijacks a sidebar already bound to another permanent session or holding a `conv-*`
 *   temporary override.
 * - Live event binds only when completely unbound (`!hostBoundSessionKey`) without forcing
 *   a view switch, or refreshes prefs/clears pending ack when already bound to the same session.
 */
export function decideSidebarStatusSync(
  input: SidebarStatusSyncInput,
): SidebarStatusSyncDecision {
  const seen = Number.isInteger(input.lastSeenSeq) && input.lastSeenSeq > 0 ? input.lastSeenSeq : 0;
  const sync = normalizeSidebarSync(input.sync);
  if (!sync || sync.seq <= seen) {
    return { kind: "ignore", nextSeenSeq: seen };
  }
  const nextSeenSeq = sync.seq;
  if (!input.initialized) {
    return { kind: "ignore", nextSeenSeq };
  }
  if (input.hostContextSessionKey && input.hostContextSessionKey !== sync.session_key) {
    return { kind: "ignore", nextSeenSeq };
  }
  if (input.hostBoundSessionKey === sync.session_key) {
    return { kind: "refresh", nextSeenSeq, sessionKey: sync.session_key };
  }
  if (!input.hostBoundSessionKey) {
    return { kind: "bind", nextSeenSeq, sessionKey: sync.session_key };
  }
  return { kind: "ignore", nextSeenSeq };
}

export type SidebarInvocationEvent = {
  seq: number;
  session_key: string;
  started_at_ms: number;
};

export type SidebarInvocationSyncInput = {
  invocation: SidebarInvocationEvent | null | undefined;
  lastSeenSeq: number;
  initialized: boolean;
  hostContextSessionKey: string | null;
  hostBoundSessionKey: string | null;
  pageBootMs?: number;
};

export type SidebarInvocationSyncDecision =
  | { kind: "ignore"; nextSeenSeq: number }
  | { kind: "bind"; nextSeenSeq: number; sessionKey: string }
  | { kind: "refresh"; nextSeenSeq: number; sessionKey: string };

export function normalizeSidebarInvocation(raw: unknown): SidebarInvocationEvent | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const seq = obj.seq;
  const key = typeof obj.session_key === "string" ? obj.session_key.trim() : "";
  const startedAtMs = obj.started_at_ms;
  if (
    typeof seq !== "number" ||
    !Number.isInteger(seq) ||
    seq <= 0 ||
    !key ||
    key.startsWith("conv-") ||
    typeof startedAtMs !== "number" ||
    !Number.isFinite(startedAtMs) ||
    startedAtMs <= 0
  ) {
    return null;
  }
  return { seq, session_key: key, started_at_ms: Math.floor(startedAtMs) };
}

/**
 * Reconciles an authoritative `PreInvocation` active-conversation event (`last_invocation`).
 *
 * A + B1 guarantees:
 * - Cold boot (`initialized === false`): ignore events recorded before `pageBootMs` (strict B1,
 *   never restore a previous conversation before the user sends a message), while accepting a
 *   message sent after `pageBootMs` even if it arrived before the first telemetry poll completed.
 * - Never override a conflicting `hostContextSessionKey`.
 * - Never clobber or auto-migrate an un-adopted `conv-*` temporary override created in the sidebar.
 * - Live post-boot message switches the shared sidebar across permanent conversations (A -> B)
 *   without forcing a view switch or mutating any session preferences.
 */
export function decideSidebarInvocationSync(
  input: SidebarInvocationSyncInput,
): SidebarInvocationSyncDecision {
  const seen = Number.isInteger(input.lastSeenSeq) && input.lastSeenSeq > 0 ? input.lastSeenSeq : 0;
  const inv = normalizeSidebarInvocation(input.invocation);
  if (!inv || inv.seq <= seen) {
    return { kind: "ignore", nextSeenSeq: seen };
  }
  const nextSeenSeq = inv.seq;

  if (input.hostContextSessionKey && input.hostContextSessionKey !== inv.session_key) {
    return { kind: "ignore", nextSeenSeq };
  }

  const hasBootBoundary =
    typeof input.pageBootMs === "number" && Number.isFinite(input.pageBootMs) && input.pageBootMs > 0;
  if (hasBootBoundary && inv.started_at_ms < (input.pageBootMs as number)) {
    return { kind: "ignore", nextSeenSeq };
  }
  if (!input.initialized && !hasBootBoundary) {
    return { kind: "ignore", nextSeenSeq };
  }

  const bound = input.hostBoundSessionKey;
  if (bound && bound.startsWith("conv-")) {
    return { kind: "ignore", nextSeenSeq };
  }
  if (bound === inv.session_key) {
    return { kind: "refresh", nextSeenSeq, sessionKey: inv.session_key };
  }
  return { kind: "bind", nextSeenSeq, sessionKey: inv.session_key };
}

export type SidebarViewEvent = {
  session_key: string;
  viewed_at_ms: number;
  mtime_us: number;
};

export type SidebarViewSyncInput = {
  view: SidebarViewEvent | null | undefined;
  lastSeenKey: string | null;
  lastSeenMtimeUs: number;
  initialized: boolean;
  hostContextSessionKey: string | null;
  hostBoundSessionKey: string | null;
  lastInvocationStartedAtMs?: number;
};

export type SidebarViewSyncDecision =
  | { kind: "ignore"; nextSeenKey: string | null; nextSeenMtimeUs: number }
  | { kind: "bind"; nextSeenKey: string; nextSeenMtimeUs: number; sessionKey: string };

export function normalizeSidebarView(raw: unknown): SidebarViewEvent | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const key = typeof obj.session_key === "string" ? obj.session_key.trim() : "";
  const viewedAtMs = obj.viewed_at_ms;
  const mtimeUs = obj.mtime_us;
  if (
    !key ||
    key.startsWith("conv-") ||
    typeof viewedAtMs !== "number" ||
    !Number.isFinite(viewedAtMs) ||
    viewedAtMs <= 0 ||
    typeof mtimeUs !== "number" ||
    !Number.isFinite(mtimeUs) ||
    mtimeUs <= 0
  ) {
    return null;
  }
  return {
    session_key: key,
    viewed_at_ms: Math.floor(viewedAtMs),
    mtime_us: Math.floor(mtimeUs),
  };
}

/**
 * Reconciles Antigravity's foreground active-tab view signal (`annotations/*.pbtxt` `last_user_view_time`).
 *
 * Guarantees:
 * - Follows foreground conversation tab switches immediately without requiring the user to send a message.
 * - On cold boot (`initialized === false`), binds immediately when unbound so the sidebar reflects the
 *   conversation currently open in Antigravity instead of staying blank or stuck on an unrelated session.
 * - Never overrides a conflicting `hostContextSessionKey`.
 * - Never clobbers an un-adopted `conv-*` temporary override created in the sidebar.
 * - Never pulls the sidebar back from a newer foreground `PreInvocation` (e.g. brand-new chat before its
 *   annotation file is written).
 */
export function decideSidebarViewSync(
  input: SidebarViewSyncInput,
): SidebarViewSyncDecision {
  const prevKey = input.lastSeenKey;
  const prevMtime = Number.isFinite(input.lastSeenMtimeUs) && input.lastSeenMtimeUs > 0 ? input.lastSeenMtimeUs : 0;
  const view = normalizeSidebarView(input.view);
  if (!view) {
    return { kind: "ignore", nextSeenKey: prevKey, nextSeenMtimeUs: prevMtime };
  }

  const nextSeenKey = view.session_key;
  const nextSeenMtimeUs = Math.max(prevMtime, view.mtime_us);
  const isNewerView =
    view.mtime_us > prevMtime || (view.session_key !== prevKey && view.mtime_us >= prevMtime);

  if (input.initialized && !isNewerView) {
    return { kind: "ignore", nextSeenKey: prevKey, nextSeenMtimeUs: prevMtime };
  }

  if (input.hostContextSessionKey && input.hostContextSessionKey !== view.session_key) {
    return { kind: "ignore", nextSeenKey, nextSeenMtimeUs };
  }

  const bound = input.hostBoundSessionKey;
  if (bound && bound.startsWith("conv-")) {
    return { kind: "ignore", nextSeenKey, nextSeenMtimeUs };
  }

  const invMs =
    typeof input.lastInvocationStartedAtMs === "number" && Number.isFinite(input.lastInvocationStartedAtMs)
      ? input.lastInvocationStartedAtMs
      : 0;
  if (invMs > 0 && invMs > view.viewed_at_ms && bound && bound !== view.session_key) {
    return { kind: "ignore", nextSeenKey, nextSeenMtimeUs };
  }

  if (bound === view.session_key) {
    return { kind: "ignore", nextSeenKey, nextSeenMtimeUs };
  }

  if (!input.initialized && bound && !isNewerView) {
    return { kind: "ignore", nextSeenKey, nextSeenMtimeUs };
  }

  return { kind: "bind", nextSeenKey, nextSeenMtimeUs, sessionKey: view.session_key };
}

export type SidebarForegroundArbitrationInput = {
  invocation: SidebarInvocationEvent | null | undefined;
  view: SidebarViewEvent | null | undefined;
  lastSeenInvocationSeq: number;
  invocationInitialized: boolean;
  lastSeenViewKey: string | null;
  lastSeenViewMtimeUs: number;
  viewInitialized: boolean;
  lastInvocationStartedAtMs: number;
  hostContextSessionKey: string | null;
  hostBoundSessionKey: string | null;
  pageBootMs?: number;
};

export type SidebarForegroundArbitrationResult = {
  action:
    | { kind: "none" }
    | { kind: "invocation_bind"; sessionKey: string; startedAtMs: number }
    | { kind: "invocation_refresh"; sessionKey: string; startedAtMs: number }
    | { kind: "view_bind"; sessionKey: string };
  nextSeenInvocationSeq: number;
  nextInvocationInitialized: boolean;
  nextSeenViewKey: string | null;
  nextSeenViewMtimeUs: number;
  nextViewInitialized: boolean;
  nextLastInvocationStartedAtMs: number;
};

/**
 * Pure single-source arbitrator for co-arriving `last_invocation` and `last_view` events
 * (used both on live telemetry polls and when flushing queued events after a session save).
 *
 * When both an unseen invocation (e.g. chat B) and a newer foreground view (e.g. user switched
 * back to chat A or into chat C) arrive together, the newer view wins unconditionally — even
 * if the sidebar is already bound to chat A — and the older invocation is consumed so it cannot
 * steal focus.
 */
export function arbitrateSidebarForegroundEvents(
  input: SidebarForegroundArbitrationInput,
): SidebarForegroundArbitrationResult {
  const normInv = normalizeSidebarInvocation(input.invocation);
  const normView = normalizeSidebarView(input.view);
  const prevInvSeq =
    Number.isInteger(input.lastSeenInvocationSeq) && input.lastSeenInvocationSeq > 0
      ? input.lastSeenInvocationSeq
      : 0;
  const prevViewMtime =
    Number.isFinite(input.lastSeenViewMtimeUs) && input.lastSeenViewMtimeUs > 0
      ? input.lastSeenViewMtimeUs
      : 0;
  const prevInvMs =
    Number.isFinite(input.lastInvocationStartedAtMs) && input.lastInvocationStartedAtMs > 0
      ? input.lastInvocationStartedAtMs
      : 0;

  const invIsUnseen = Boolean(normInv && normInv.seq > prevInvSeq);
  const viewBlockedByHostOrTemp = Boolean(
    normView &&
      ((input.hostContextSessionKey && input.hostContextSessionKey !== normView.session_key) ||
        (input.hostBoundSessionKey && input.hostBoundSessionKey.startsWith("conv-"))),
  );
  const viewBeatsInv = Boolean(
    normView &&
      invIsUnseen &&
      normInv &&
      normView.session_key !== normInv.session_key &&
      normView.viewed_at_ms > normInv.started_at_ms &&
      !viewBlockedByHostOrTemp,
  );

  if (viewBeatsInv && normInv && normView) {
    const viewDec = decideSidebarViewSync({
      view: normView,
      lastSeenKey: input.lastSeenViewKey,
      lastSeenMtimeUs: prevViewMtime,
      initialized: input.viewInitialized,
      hostContextSessionKey: input.hostContextSessionKey,
      hostBoundSessionKey: input.hostBoundSessionKey,
      lastInvocationStartedAtMs: prevInvMs,
    });
    return {
      action: viewDec.kind === "bind" ? { kind: "view_bind", sessionKey: viewDec.sessionKey } : { kind: "none" },
      nextSeenInvocationSeq: Math.max(prevInvSeq, normInv.seq),
      nextInvocationInitialized: true,
      nextSeenViewKey: viewDec.nextSeenKey,
      nextSeenViewMtimeUs: viewDec.nextSeenMtimeUs,
      nextViewInitialized: true,
      nextLastInvocationStartedAtMs: prevInvMs,
    };
  }

  const invDec = decideSidebarInvocationSync({
    invocation: normInv,
    lastSeenSeq: prevInvSeq,
    initialized: input.invocationInitialized,
    hostContextSessionKey: input.hostContextSessionKey,
    hostBoundSessionKey: input.hostBoundSessionKey,
    pageBootMs: input.pageBootMs,
  });
  if (invDec.kind === "bind" || invDec.kind === "refresh") {
    const appliedMs = normInv ? Math.max(prevInvMs, normInv.started_at_ms) : prevInvMs;
    const consumeOlderView = Boolean(normView && (!normInv || normView.viewed_at_ms <= normInv.started_at_ms));
    return {
      action:
        invDec.kind === "bind"
          ? { kind: "invocation_bind", sessionKey: invDec.sessionKey, startedAtMs: appliedMs }
          : { kind: "invocation_refresh", sessionKey: invDec.sessionKey, startedAtMs: appliedMs },
      nextSeenInvocationSeq: invDec.nextSeenSeq,
      nextInvocationInitialized: true,
      nextSeenViewKey: consumeOlderView && normView ? normView.session_key : input.lastSeenViewKey,
      nextSeenViewMtimeUs: consumeOlderView && normView ? Math.max(prevViewMtime, normView.mtime_us) : prevViewMtime,
      nextViewInitialized: consumeOlderView ? true : input.viewInitialized,
      nextLastInvocationStartedAtMs: appliedMs,
    };
  }

  const viewDec = decideSidebarViewSync({
    view: normView,
    lastSeenKey: input.lastSeenViewKey,
    lastSeenMtimeUs: prevViewMtime,
    initialized: input.viewInitialized,
    hostContextSessionKey: input.hostContextSessionKey,
    hostBoundSessionKey: input.hostBoundSessionKey,
    lastInvocationStartedAtMs: prevInvMs,
  });
  return {
    action: viewDec.kind === "bind" ? { kind: "view_bind", sessionKey: viewDec.sessionKey } : { kind: "none" },
    nextSeenInvocationSeq: invDec.nextSeenSeq,
    nextInvocationInitialized: true,
    nextSeenViewKey: viewDec.nextSeenKey,
    nextSeenViewMtimeUs: viewDec.nextSeenMtimeUs,
    nextViewInitialized: true,
    nextLastInvocationStartedAtMs: prevInvMs,
  };
}
