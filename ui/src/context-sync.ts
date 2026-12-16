export type ConfigSyncSnapshot = {
  codex_enabled: boolean;
  delegation_strategy: "balanced" | "codex_first";
  orchestration_note: string;
};

export type PendingConfigSyncState = {
  sessionKey: string;
  baseline: ConfigSyncSnapshot;
} | null;

export type ContextAttachReason =
  | "temp_override"
  | "pending_config"
  | "quota_alert"
  | "unbound_sync";

export type ContextSyncDecision =
  | { kind: "skip_stale" }
  | { kind: "empty" }
  | { kind: "attach"; reason: ContextAttachReason; key: string };

export type ContextSyncPrefsLike = {
  session_key?: string | null;
  has_session_override?: boolean;
  codex_enabled: boolean;
  global_codex_enabled?: boolean;
  delegation_strategy: "balanced" | "codex_first";
  orchestration_note?: string;
};

export type DecideModelContextInput = {
  hostBoundSessionKey: string | null;
  prefs: ContextSyncPrefsLike;
  pendingConfigSync: PendingConfigSyncState;
  shouldAutoAttachUnboundSync: boolean;
  autoSyncContextAttached: boolean;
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

export function captureConfigSyncSnapshot(prefs: ContextSyncPrefsLike): ConfigSyncSnapshot {
  return {
    codex_enabled: Boolean(prefs.codex_enabled),
    delegation_strategy: prefs.delegation_strategy === "codex_first" ? "codex_first" : "balanced",
    orchestration_note: (prefs.orchestration_note || "").trim(),
  };
}

/**
 * Determines whether a sidebar-initiated config change on a permanently bound conversation
 * requires attaching a transient model-context pill so the model learns about it before
 * its next turn.
 *
 * - Any codex_enabled change relative to the conversation's synced baseline attaches a
 *   transient pill:
 *   - false -> true: notify the model that Codex was enabled.
 *   - true -> false: conversation previously joined/enabled Codex, so notify the model
 *     once that Codex was disabled (auto-cleared when acknowledged via agy-codex-open-status).
 *   - false -> true -> false (reverted before sending): matches baseline -> no pill.
 * - While Codex is ON, changing delegation strategy or orchestration note also attaches a
 *   transient pill that clears on the next tool call.
 */
export function needsConfigSyncNotice(
  baseline: ConfigSyncSnapshot,
  current: ContextSyncPrefsLike,
): boolean {
  if (Boolean(current.codex_enabled) !== baseline.codex_enabled) return true;
  if (!current.codex_enabled) return false;
  const currentStrategy = current.delegation_strategy === "codex_first" ? "codex_first" : "balanced";
  if (currentStrategy !== baseline.delegation_strategy) return true;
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
      // As soon as a permanent key replaces an unbound auto-follow pill, clear it immediately.
      if (!isTempKey && input.autoSyncContextAttached) {
        return { kind: "empty" };
      }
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

  if (!codexUnavailable && input.shouldAutoAttachUnboundSync) {
    return { kind: "attach", reason: "unbound_sync", key: "" };
  }
  if (input.hasAgyAlert) {
    return { kind: "attach", reason: "quota_alert", key: "" };
  }
  return { kind: "empty" };
}
