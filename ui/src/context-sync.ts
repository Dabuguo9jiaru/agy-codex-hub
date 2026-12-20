export type ExecutionBiasLike = "capability_native" | "codex_heavy" | "agy_heavy";
export type AutonomyLevelLike = "autopilot" | "checkpoint" | "copilot";
export type QuotaElasticityLike = { enabled?: boolean; mode?: "balanced" | "conservative" | "aggressive" };

export type ConfigSyncSnapshot = {
  codex_enabled: boolean;
  default_profile: string;
  execution_bias: ExecutionBiasLike;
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

export type ContextSyncPrefsLike = {
  session_key?: string | null;
  has_session_override?: boolean;
  codex_enabled: boolean;
  global_codex_enabled?: boolean;
  default_profile?: string;
  execution_bias?: ExecutionBiasLike;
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

function normBias(raw: unknown): ExecutionBiasLike {
  if (raw === "codex_heavy") return "codex_heavy";
  if (raw === "agy_heavy") return "agy_heavy";
  return "capability_native";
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
  const enabled = raw?.enabled !== false;
  const mode = raw?.mode === "conservative" ? "conservative" : raw?.mode === "aggressive" ? "aggressive" : "balanced";
  return `${enabled ? "on" : "off"}:${mode}`;
}

export function captureConfigSyncSnapshot(prefs: ContextSyncPrefsLike): ConfigSyncSnapshot {
  return {
    codex_enabled: Boolean(prefs.codex_enabled),
    default_profile: normProfile(prefs.default_profile),
    execution_bias: normBias(prefs.execution_bias),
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
  if (normProfile(current.default_profile) !== baseline.default_profile) return true;
  if (normBias(current.execution_bias) !== baseline.execution_bias) return true;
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

export type SidebarActivationEvent = {
  seq: number;
  session_key: string;
  codex_enabled: boolean;
  at: number;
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
  return { seq, session_key: key, codex_enabled: enabled, at: Math.floor(at) };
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
  const isPostBoot = hasBootBoundary && act.at * 1000 >= (input.pageBootMs as number);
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
