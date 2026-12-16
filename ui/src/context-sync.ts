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
};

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
  if (key) {
    const isTempKey = key.startsWith("conv-");
    if (input.prefs.session_key !== key) {
      // As soon as a permanent key replaces an unbound auto-follow pill, clear it immediately.
      if (!isTempKey && input.autoSyncContextAttached) {
        return { kind: "empty" };
      }
      return { kind: "skip_stale" };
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

  if (input.shouldAutoAttachUnboundSync) {
    return { kind: "attach", reason: "unbound_sync", key: "" };
  }
  if (input.hasAgyAlert) {
    return { kind: "attach", reason: "quota_alert", key: "" };
  }
  return { kind: "empty" };
}
