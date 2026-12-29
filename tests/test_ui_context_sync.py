"""Unit tests for selective sidebar model-context attachment (`ui/src/context-sync.ts`)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
CONTEXT_SYNC_SRC = UI_DIR / "src" / "context-sync.ts"


_NODE_TEST_DRIVER = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

const uiDir = process.env.UI_DIR;
const srcPath = process.env.CONTEXT_SYNC_SRC;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

const built = await esbuild.build({
  entryPoints: [srcPath],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const code = built.outputFiles[0].text;
const mod = await import(`data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`);

const {
  arbitrateSidebarForegroundEvents,
  captureConfigSyncSnapshot,
  needsConfigSyncNotice,
  updatePendingConfigSync,
  decideModelContextAction,
  decideSidebarActivationSync,
  decideSidebarInvocationSync,
  decideSidebarStatusSync,
  decideSidebarViewSync,
  normalizeSidebarActivation,
  normalizeSidebarInvocation,
  normalizeSidebarSync,
  normalizeSidebarView,
} = mod;

const baseInput = {
  hostBoundSessionKey: "0933734b-32bf-4b26-93a6-5c3ecc2582db",
  prefs: {
    session_key: "0933734b-32bf-4b26-93a6-5c3ecc2582db",
    has_session_override: false,
    codex_enabled: false,
    default_profile: "auto",
    collaboration_intensity: "standard",
    default_autonomy: "checkpoint",
    quota_elasticity: { enabled: true, mode: "balanced" },
    orchestration_note: "",
  },
  pendingConfigSync: null,
  hasAgyAlert: false,
  hasCodexGuardPaused: false,
  hasQuotaDecisions: false,
};

// 1. Bound permanent session following global defaults -> empty (no pill).
assert.deepEqual(decideModelContextAction(baseInput), { kind: "empty" });

// 2. Bound permanent session already enabled & steady -> empty (no pill).
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    prefs: { ...baseInput.prefs, has_session_override: true, codex_enabled: true },
  }),
  { kind: "empty" },
);

// 3. Bound permanent session previously enabled (joined chat): user toggles Codex OFF (true -> false) -> attach once,
//    and toggling back ON (true -> false -> true) before sending clears it immediately.
const prevEnabled = captureConfigSyncSnapshot({ ...baseInput.prefs, codex_enabled: true });
const nextDisabledPrefs = { ...baseInput.prefs, has_session_override: true, codex_enabled: false };
const afterDisable = updatePendingConfigSync(null, baseInput.hostBoundSessionKey, prevEnabled, nextDisabledPrefs);
assert.ok(afterDisable);
assert.deepEqual(
  decideModelContextAction({ ...baseInput, prefs: nextDisabledPrefs, pendingConfigSync: afterDisable }),
  { kind: "attach", reason: "pending_config", key: baseInput.hostBoundSessionKey },
);
const afterReEnable = updatePendingConfigSync(
  afterDisable,
  baseInput.hostBoundSessionKey,
  captureConfigSyncSnapshot(nextDisabledPrefs),
  { ...baseInput.prefs, has_session_override: true, codex_enabled: true },
);
assert.equal(afterReEnable, null);

// 4. Bound permanent session (initially OFF / never enabled): user toggles Codex ON (false -> true) -> pending_config pill.
const prevDisabled = captureConfigSyncSnapshot(baseInput.prefs);
const nextEnabledPrefs = { ...baseInput.prefs, has_session_override: true, codex_enabled: true };
const afterEnable = updatePendingConfigSync(null, baseInput.hostBoundSessionKey, prevDisabled, nextEnabledPrefs);
assert.ok(afterEnable);
assert.deepEqual(
  decideModelContextAction({ ...baseInput, prefs: nextEnabledPrefs, pendingConfigSync: afterEnable }),
  { kind: "attach", reason: "pending_config", key: baseInput.hostBoundSessionKey },
);

// 5. Reverting toggle back to OFF (false -> true -> false) before sending clears pending_config immediately -> empty!
const afterRevert = updatePendingConfigSync(
  afterEnable,
  baseInput.hostBoundSessionKey,
  captureConfigSyncSnapshot(nextEnabledPrefs),
  nextDisabledPrefs,
);
assert.equal(afterRevert, null);
assert.deepEqual(
  decideModelContextAction({ ...baseInput, prefs: nextDisabledPrefs, pendingConfigSync: afterRevert }),
  { kind: "empty" },
);

// 6. Changing collaboration_intensity / profile / autonomy / elasticity or orchestration_note while Codex ON -> pending_config; reverting clears it.
const stratChangedPrefs = { ...nextEnabledPrefs, collaboration_intensity: "strict" };
const afterStratChange = updatePendingConfigSync(
  null,
  baseInput.hostBoundSessionKey,
  captureConfigSyncSnapshot(nextEnabledPrefs),
  stratChangedPrefs,
);
assert.ok(afterStratChange);
assert.deepEqual(
  decideModelContextAction({ ...baseInput, prefs: stratChangedPrefs, pendingConfigSync: afterStratChange }),
  { kind: "attach", reason: "pending_config", key: baseInput.hostBoundSessionKey },
);
const afterStratRevert = updatePendingConfigSync(
  afterStratChange,
  baseInput.hostBoundSessionKey,
  captureConfigSyncSnapshot(stratChangedPrefs),
  nextEnabledPrefs,
);
assert.equal(afterStratRevert, null);

// 7. Changing backend-only fields (model/effort/exhausted_behavior) while Codex ON -> no pill.
assert.equal(
  updatePendingConfigSync(
    null,
    baseInput.hostBoundSessionKey,
    captureConfigSyncSnapshot(nextEnabledPrefs),
    { ...nextEnabledPrefs },
  ),
  null,
);

// 8. Temporary conv-* key: attach only when enabling Codex or overriding a global_codex_enabled=true default.
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: "conv-abc123456789",
    prefs: {
      ...baseInput.prefs,
      session_key: "conv-abc123456789",
      has_session_override: true,
      codex_enabled: false,
      global_codex_enabled: false,
    },
  }),
  { kind: "empty" },
);
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: "conv-abc123456789",
    prefs: {
      ...baseInput.prefs,
      session_key: "conv-abc123456789",
      has_session_override: true,
      codex_enabled: true,
      global_codex_enabled: false,
    },
  }),
  { kind: "attach", reason: "temp_override", key: "conv-abc123456789" },
);
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: "conv-abc123456789",
    prefs: {
      ...baseInput.prefs,
      session_key: "conv-abc123456789",
      has_session_override: true,
      codex_enabled: false,
      global_codex_enabled: true,
    },
  }),
  { kind: "attach", reason: "temp_override", key: "conv-abc123456789" },
);

// 9. Unbound sidebar attaches zero identity-sync pills (A+B1 relies on PreInvocation hook); mismatched prefs stay skip_stale.
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: null,
  }),
  { kind: "empty" },
);
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: "0933734b-32bf-4b26-93a6-5c3ecc2582db",
    prefs: { ...baseInput.prefs, session_key: "other-session-id" },
  }),
  { kind: "skip_stale" },
);

// 10. Active AGY alert / Codex quota pause (when enabled) / offline quota decision -> quota_alert pill.
assert.deepEqual(
  decideModelContextAction({ ...baseInput, hasAgyAlert: true }),
  { kind: "attach", reason: "quota_alert", key: baseInput.hostBoundSessionKey },
);
assert.deepEqual(
  decideModelContextAction({ ...baseInput, hasCodexGuardPaused: true }),
  { kind: "empty" }, // Codex is disabled so Codex guard pause does not attach.
);
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    prefs: { ...nextEnabledPrefs },
    hasCodexGuardPaused: true,
  }),
  { kind: "attach", reason: "quota_alert", key: baseInput.hostBoundSessionKey },
);
assert.deepEqual(
  decideModelContextAction({ ...baseInput, hasQuotaDecisions: true }),
  { kind: "attach", reason: "quota_alert", key: baseInput.hostBoundSessionKey },
);
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: null,
    hasAgyAlert: true,
  }),
  { kind: "attach", reason: "quota_alert", key: "" },
);

// 12. Sidebar /codex activation sync (live poll + strict B1 pageBootMs boundary + host isolation).
const nowT = 1_800_000_000;
const bootMs = nowT * 1000;
assert.equal(normalizeSidebarActivation({ seq: 0, session_key: "chat-a", codex_enabled: true, at: nowT }), null);
assert.equal(normalizeSidebarActivation({ seq: 1, session_key: "conv-temp", codex_enabled: true, at: nowT }), null);

// Live /codex activation while sidebar is open & unbound -> binds, switches to session view, advances seq.
assert.deepEqual(
  decideSidebarActivationSync({
    activation: { seq: 1, session_key: "chat-a", codex_enabled: true, at: nowT },
    lastSeenSeq: 0,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: null,
    pageBootMs: bootMs,
  }),
  { kind: "apply", nextSeenSeq: 1, sessionKey: "chat-a", codexEnabled: true, switchToSessionView: true },
);

// Already-seen seq -> ignored.
assert.deepEqual(
  decideSidebarActivationSync({
    activation: { seq: 1, session_key: "chat-a", codex_enabled: true, at: nowT },
    lastSeenSeq: 1,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
    pageBootMs: bootMs,
  }),
  { kind: "ignore", nextSeenSeq: 1 },
);

// Host context pinned to a different conversation -> never hijacks chat-b.
assert.deepEqual(
  decideSidebarActivationSync({
    activation: { seq: 2, session_key: "chat-a", codex_enabled: true, at: nowT },
    lastSeenSeq: 1,
    initialized: true,
    hostContextSessionKey: "chat-b",
    hostBoundSessionKey: "chat-b",
    pageBootMs: bootMs,
  }),
  { kind: "ignore", nextSeenSeq: 2 },
);

// Cold boot with pre-reload activation (even 15s ago) while unbound -> ignored under strict B1.
assert.deepEqual(
  decideSidebarActivationSync({
    activation: { seq: 5, session_key: "chat-old", codex_enabled: true, at: nowT - 15 },
    lastSeenSeq: 0,
    initialized: false,
    hostContextSessionKey: null,
    hostBoundSessionKey: null,
    pageBootMs: bootMs,
  }),
  { kind: "ignore", nextSeenSeq: 5 },
);

// Cold boot with post-boot /codex activation (fired after pageBootMs before first poll) -> applies immediately.
assert.deepEqual(
  decideSidebarActivationSync({
    activation: { seq: 6, session_key: "chat-fresh", codex_enabled: true, at: nowT + 1 },
    lastSeenSeq: 0,
    initialized: false,
    hostContextSessionKey: null,
    hostBoundSessionKey: null,
    pageBootMs: bootMs,
  }),
  { kind: "apply", nextSeenSeq: 6, sessionKey: "chat-fresh", codexEnabled: true, switchToSessionView: true },
);

// Live disable for chat-a must NOT disturb a sidebar bound to chat-b, but DOES apply to chat-a.
assert.deepEqual(
  decideSidebarActivationSync({
    activation: { seq: 7, session_key: "chat-a", codex_enabled: false, at: nowT + 2 },
    lastSeenSeq: 6,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-b",
    pageBootMs: bootMs,
  }),
  { kind: "ignore", nextSeenSeq: 7 },
);
assert.deepEqual(
  decideSidebarActivationSync({
    activation: { seq: 7, session_key: "chat-a", codex_enabled: false, at: nowT + 2 },
    lastSeenSeq: 6,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
    pageBootMs: bootMs,
  }),
  { kind: "apply", nextSeenSeq: 7, sessionKey: "chat-a", codexEnabled: false, switchToSessionView: false },
);

// 11. Pending config takes precedence over quota_alert (config text already includes quota/decision lines).
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    prefs: nextEnabledPrefs,
    pendingConfigSync: afterEnable,
    hasAgyAlert: true,
  }),
  { kind: "attach", reason: "pending_config", key: baseInput.hostBoundSessionKey },
);

// 12. Orchestration note change triggers notice and trims whitespace.
assert.equal(
  needsConfigSyncNotice(
    captureConfigSyncSnapshot({ ...nextEnabledPrefs, orchestration_note: "  keep concise  " }),
    { ...nextEnabledPrefs, orchestration_note: "keep concise" },
  ),
  false,
);
assert.equal(
  needsConfigSyncNotice(
    captureConfigSyncSnapshot(nextEnabledPrefs),
    { ...nextEnabledPrefs, orchestration_note: "always run smoke tests" },
  ),
  true,
);

// 13. PreInvocation active-conversation tracking (`last_invocation`, A + B1):
//     strict cold-boot B1 boundary, post-boot first message accepted before first poll,
//     A -> B -> A switching across permanent sessions, hostContext & conv-* protection.
assert.equal(normalizeSidebarInvocation({ seq: 0, session_key: "chat-a", started_at_ms: bootMs }), null);
assert.equal(normalizeSidebarInvocation({ seq: 1, session_key: "conv-temp", started_at_ms: bootMs }), null);
assert.equal(normalizeSidebarInvocation({ seq: 1, session_key: "chat-a", started_at_ms: 0 }), null);
assert.deepEqual(normalizeSidebarInvocation({ seq: 2, session_key: " chat-a ", started_at_ms: bootMs + 0.8 }), {
  seq: 2,
  session_key: "chat-a",
  started_at_ms: bootMs,
});

// Cold boot with pre-reload invocation (even 1ms before bootMs) -> strict B1 ignore, advances baseline.
assert.deepEqual(
  decideSidebarInvocationSync({
    invocation: { seq: 3, session_key: "chat-prev", started_at_ms: bootMs - 1 },
    lastSeenSeq: 0,
    initialized: false,
    hostContextSessionKey: null,
    hostBoundSessionKey: null,
    pageBootMs: bootMs,
  }),
  { kind: "ignore", nextSeenSeq: 3 },
);

// Cold boot with post-reload first message (started_at_ms >= bootMs, sent before first poll returned) -> binds immediately!
assert.deepEqual(
  decideSidebarInvocationSync({
    invocation: { seq: 4, session_key: "chat-a", started_at_ms: bootMs + 250 },
    lastSeenSeq: 0,
    initialized: false,
    hostContextSessionKey: null,
    hostBoundSessionKey: null,
    pageBootMs: bootMs,
  }),
  { kind: "bind", nextSeenSeq: 4, sessionKey: "chat-a" },
);

// Live same-session message -> refresh without re-binding.
assert.deepEqual(
  decideSidebarInvocationSync({
    invocation: { seq: 5, session_key: "chat-a", started_at_ms: bootMs + 5000 },
    lastSeenSeq: 4,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
    pageBootMs: bootMs,
  }),
  { kind: "refresh", nextSeenSeq: 5, sessionKey: "chat-a" },
);

// Live message in another permanent conversation (A -> B -> A) -> follows automatically!
assert.deepEqual(
  decideSidebarInvocationSync({
    invocation: { seq: 6, session_key: "chat-b", started_at_ms: bootMs + 10000 },
    lastSeenSeq: 5,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
    pageBootMs: bootMs,
  }),
  { kind: "bind", nextSeenSeq: 6, sessionKey: "chat-b" },
);
assert.deepEqual(
  decideSidebarInvocationSync({
    invocation: { seq: 7, session_key: "chat-a", started_at_ms: bootMs + 15000 },
    lastSeenSeq: 6,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-b",
    pageBootMs: bootMs,
  }),
  { kind: "bind", nextSeenSeq: 7, sessionKey: "chat-a" },
);

// Pending un-adopted conv-* temp override must NOT be overwritten by hook event before adoption.
assert.deepEqual(
  decideSidebarInvocationSync({
    invocation: { seq: 8, session_key: "chat-a", started_at_ms: bootMs + 20000 },
    lastSeenSeq: 7,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "conv-temp123456",
    pageBootMs: bootMs,
  }),
  { kind: "ignore", nextSeenSeq: 8 },
);

// Conflicting hostContextSessionKey always wins.
assert.deepEqual(
  decideSidebarInvocationSync({
    invocation: { seq: 9, session_key: "chat-a", started_at_ms: bootMs + 25000 },
    lastSeenSeq: 8,
    initialized: true,
    hostContextSessionKey: "chat-b",
    hostBoundSessionKey: "chat-b",
    pageBootMs: bootMs,
  }),
  { kind: "ignore", nextSeenSeq: 9 },
);

// Delayed pre-boot invocation arriving AFTER initialization (e.g. slow hook write after B activated) -> still ignored under strict B1.
assert.deepEqual(
  decideSidebarInvocationSync({
    invocation: { seq: 10, session_key: "chat-prev", started_at_ms: bootMs - 1 },
    lastSeenSeq: 9,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-b",
    pageBootMs: bootMs,
  }),
  { kind: "ignore", nextSeenSeq: 10 },
);

// 14. Plain status sync (`last_sync`) reconciliation: cold boot ignored, live binds only when unbound,
//     never hijacks another permanent session or `conv-*` temp override, and refreshes same-session ack.
assert.equal(normalizeSidebarSync({ seq: 0, session_key: "chat-a", at: nowT }), null);
assert.equal(normalizeSidebarSync({ seq: 1, session_key: "conv-temp", at: nowT }), null);
assert.deepEqual(normalizeSidebarSync({ seq: 2, session_key: " chat-a ", at: nowT + 0.9 }), {
  seq: 2,
  session_key: "chat-a",
  at: nowT,
});

// Cold boot establishes seq baseline only -> ignore (no cross-chat leak).
assert.deepEqual(
  decideSidebarStatusSync({
    sync: { seq: 3, session_key: "chat-old", at: nowT },
    lastSeenSeq: 0,
    initialized: false,
    hostContextSessionKey: null,
    hostBoundSessionKey: null,
  }),
  { kind: "ignore", nextSeenSeq: 3 },
);

// Live sync while completely unbound -> bind without switching view.
assert.deepEqual(
  decideSidebarStatusSync({
    sync: { seq: 4, session_key: "chat-a", at: nowT + 5 },
    lastSeenSeq: 3,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: null,
  }),
  { kind: "bind", nextSeenSeq: 4, sessionKey: "chat-a" },
);

// Live sync for already-bound same session -> refresh (clears pending disable/config ack).
assert.deepEqual(
  decideSidebarStatusSync({
    sync: { seq: 5, session_key: "chat-a", at: nowT + 10 },
    lastSeenSeq: 4,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
  }),
  { kind: "refresh", nextSeenSeq: 5, sessionKey: "chat-a" },
);

// 15. Foreground active-tab view sync (`last_view`): follows tab switches without requiring a new message.
assert.equal(normalizeSidebarView({ session_key: "conv-temp", viewed_at_ms: 1000, mtime_us: 1000 }), null);
assert.deepEqual(
  normalizeSidebarView({ session_key: " chat-a ", viewed_at_ms: 1797904450218.9, mtime_us: 1797904450227000 }),
  { session_key: "chat-a", viewed_at_ms: 1797904450218, mtime_us: 1797904450227000 },
);

// Cold boot when unbound -> binds immediately to currently viewed conversation
assert.deepEqual(
  decideSidebarViewSync({
    view: { session_key: "chat-a", viewed_at_ms: 1797904450218, mtime_us: 1797904450227000 },
    lastSeenKey: null,
    lastSeenMtimeUs: 0,
    initialized: false,
    hostContextSessionKey: null,
    hostBoundSessionKey: null,
    lastInvocationStartedAtMs: 0,
  }),
  { kind: "bind", nextSeenKey: "chat-a", nextSeenMtimeUs: 1797904450227000, sessionKey: "chat-a" },
);

// Live tab switch (chat-a -> chat-b) without sending a message -> follows immediately!
assert.deepEqual(
  decideSidebarViewSync({
    view: { session_key: "chat-b", viewed_at_ms: 1797904500500, mtime_us: 1797904500505000 },
    lastSeenKey: "chat-a",
    lastSeenMtimeUs: 1797904450227000,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
    lastInvocationStartedAtMs: 1797904451000,
  }),
  { kind: "bind", nextSeenKey: "chat-b", nextSeenMtimeUs: 1797904500505000, sessionKey: "chat-b" },
);

// Newer foreground PreInvocation (even 500ms newer!) in brand-new chat-c must NOT be pulled back to chat-b
assert.deepEqual(
  decideSidebarViewSync({
    view: { session_key: "chat-b", viewed_at_ms: 1797904500500, mtime_us: 1797904500505000 },
    lastSeenKey: "chat-a",
    lastSeenMtimeUs: 1797904450227000,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-c",
    lastInvocationStartedAtMs: 1797904501000,
  }),
  { kind: "ignore", nextSeenKey: "chat-b", nextSeenMtimeUs: 1797904500505000 },
);

// Pending conv-* temporary override must NOT be clobbered by view sync
assert.deepEqual(
  decideSidebarViewSync({
    view: { session_key: "chat-b", viewed_at_ms: 1797904500500, mtime_us: 1797904500505000 },
    lastSeenKey: "chat-a",
    lastSeenMtimeUs: 1797904450227000,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "conv-temp123456",
    lastInvocationStartedAtMs: 0,
  }),
  { kind: "ignore", nextSeenKey: "chat-b", nextSeenMtimeUs: 1797904500505000 },
);

// Conflicting hostContextSessionKey always wins
assert.deepEqual(
  decideSidebarViewSync({
    view: { session_key: "chat-b", viewed_at_ms: 1797904500500, mtime_us: 1797904500505000 },
    lastSeenKey: "chat-a",
    lastSeenMtimeUs: 1797904450227000,
    initialized: true,
    hostContextSessionKey: "chat-a",
    hostBoundSessionKey: "chat-a",
    lastInvocationStartedAtMs: 0,
  }),
  { kind: "ignore", nextSeenKey: "chat-b", nextSeenMtimeUs: 1797904500505000 },
);

// 16. Unified foreground arbitration (`arbitrateSidebarForegroundEvents`):
// (a) Already bound to A; user sent message in B then switched back to A in the same poll window ->
//     newer view A wins (stays on A, consumes older invocation B so B cannot hijack!)
const stayOnA = arbitrateSidebarForegroundEvents({
  invocation: { seq: 12, session_key: "chat-b", started_at_ms: bootMs + 50000 },
  view: { session_key: "chat-a", viewed_at_ms: bootMs + 51000, mtime_us: (bootMs + 51005) * 1000 },
  lastSeenInvocationSeq: 11,
  invocationInitialized: true,
  lastSeenViewKey: "chat-a",
  lastSeenViewMtimeUs: (bootMs + 1000) * 1000,
  viewInitialized: true,
  lastInvocationStartedAtMs: bootMs + 1000,
  hostContextSessionKey: null,
  hostBoundSessionKey: "chat-a",
  pageBootMs: bootMs,
});
assert.deepEqual(stayOnA.action, { kind: "none" });
assert.equal(stayOnA.nextSeenInvocationSeq, 12);
assert.equal(stayOnA.nextSeenViewKey, "chat-a");

// (b) Queued during save: older invocation B + newer view C arrive together -> newer view C wins!
const queuedSwitchToC = arbitrateSidebarForegroundEvents({
  invocation: { seq: 13, session_key: "chat-b", started_at_ms: bootMs + 52000 },
  view: { session_key: "chat-c", viewed_at_ms: bootMs + 53000, mtime_us: (bootMs + 53005) * 1000 },
  lastSeenInvocationSeq: 12,
  invocationInitialized: true,
  lastSeenViewKey: "chat-a",
  lastSeenViewMtimeUs: (bootMs + 51005) * 1000,
  viewInitialized: true,
  lastInvocationStartedAtMs: bootMs + 1000,
  hostContextSessionKey: null,
  hostBoundSessionKey: "chat-a",
  pageBootMs: bootMs,
});
assert.deepEqual(queuedSwitchToC.action, { kind: "view_bind", sessionKey: "chat-c" });
assert.equal(queuedSwitchToC.nextSeenInvocationSeq, 13);
assert.equal(queuedSwitchToC.nextSeenViewKey, "chat-c");

// (c) Newer invocation C (brand-new chat without annotation yet) + older view B -> C wins and consumes B!
const invWinsOverOlderView = arbitrateSidebarForegroundEvents({
  invocation: { seq: 14, session_key: "chat-c", started_at_ms: bootMs + 55000 },
  view: { session_key: "chat-b", viewed_at_ms: bootMs + 54500, mtime_us: (bootMs + 54505) * 1000 },
  lastSeenInvocationSeq: 13,
  invocationInitialized: true,
  lastSeenViewKey: "chat-a",
  lastSeenViewMtimeUs: (bootMs + 51005) * 1000,
  viewInitialized: true,
  lastInvocationStartedAtMs: bootMs + 1000,
  hostContextSessionKey: null,
  hostBoundSessionKey: "chat-a",
  pageBootMs: bootMs,
});
assert.deepEqual(invWinsOverOlderView.action, {
  kind: "invocation_bind",
  sessionKey: "chat-c",
  startedAtMs: bootMs + 55000,
});
assert.equal(invWinsOverOlderView.nextSeenViewKey, "chat-b");
assert.equal(invWinsOverOlderView.nextSeenViewMtimeUs, (bootMs + 54505) * 1000);

// Live sync from another conversation must NOT hijack a bound sidebar or a `conv-*` temp override.
assert.deepEqual(
  decideSidebarStatusSync({
    sync: { seq: 6, session_key: "chat-b", at: nowT + 12 },
    lastSeenSeq: 5,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
  }),
  { kind: "ignore", nextSeenSeq: 6 },
);
assert.deepEqual(
  decideSidebarStatusSync({
    sync: { seq: 7, session_key: "chat-b", at: nowT + 14 },
    lastSeenSeq: 6,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "conv-temp123456",
  }),
  { kind: "ignore", nextSeenSeq: 7 },
);

// Host context pinned to chat-b -> rejects sync for chat-a even if hostBoundSessionKey is null.
assert.deepEqual(
  decideSidebarStatusSync({
    sync: { seq: 8, session_key: "chat-a", at: nowT + 16 },
    lastSeenSeq: 7,
    initialized: true,
    hostContextSessionKey: "chat-b",
    hostBoundSessionKey: null,
  }),
  { kind: "ignore", nextSeenSeq: 8 },
);

// Auto-restored permanent session (passed as effectiveBoundKey = hostBound ?? currentSession) must NOT be hijacked by chat-b,
// while a matching sync for chat-a refreshes cleanly.
assert.deepEqual(
  decideSidebarStatusSync({
    sync: { seq: 9, session_key: "chat-b", at: nowT + 18 },
    lastSeenSeq: 8,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
  }),
  { kind: "ignore", nextSeenSeq: 9 },
);
assert.deepEqual(
  decideSidebarStatusSync({
    sync: { seq: 10, session_key: "chat-a", at: nowT + 20 },
    lastSeenSeq: 9,
    initialized: true,
    hostContextSessionKey: null,
    hostBoundSessionKey: "chat-a",
  }),
  { kind: "refresh", nextSeenSeq: 10, sessionKey: "chat-a" },
);

console.log(JSON.stringify({ ok: true, cases: 14 }));
"""


class UiContextSyncTests(unittest.TestCase):
    def test_selective_context_sync_scenarios(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed")
        if not (UI_DIR / "node_modules" / "esbuild").exists():
            self.skipTest("ui/node_modules/esbuild is not installed")

        env = {
            **dict(__import__("os").environ),
            "UI_DIR": str(UI_DIR),
            "CONTEXT_SYNC_SRC": str(CONTEXT_SYNC_SRC),
        }
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", _NODE_TEST_DRIVER],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"node context-sync test failed:\nstdout={proc.stdout}\nstderr={proc.stderr}",
        )
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload.get("cases"), 14)

    def test_ui_entrypoints_csp_guard_and_version_sync(self) -> None:
        from codex_mcp.__version__ import __version__
        import re
        import tomllib

        pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(pyproject["project"]["version"], __version__)

        ui_pkg = json.loads((UI_DIR / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(ui_pkg["version"], __version__)

        shared_text = (UI_DIR / "src" / "shared.ts").read_text(encoding="utf-8")
        ver_match = re.search(r'export\s+const\s+APP_VERSION\s*=\s*"([^"]+)"', shared_text)
        self.assertIsNotNone(ver_match)
        self.assertEqual(ver_match.group(1), __version__)

        build_script = (UI_DIR / "build.mjs").read_text(encoding="utf-8")
        for expected_ref in ("pyproject.toml", "__version__.py", "package.json", "APP_VERSION"):
            self.assertIn(
                expected_ref,
                build_script,
                f"ui/build.mjs must verify version consistency against {expected_ref}",
            )

        for entry in ("sidebar.ts", "dashboard.ts", "card.ts"):
            lines = [
                line.strip()
                for line in (UI_DIR / "src" / entry).read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.strip().startswith("//")
            ]
            self.assertTrue(
                lines and lines[0] == 'import "./zod-csp.js";',
                f"{entry} must import './zod-csp.js' as its first executable statement for strict CSP compatibility",
            )

    def test_quota_failure_recovery_uses_telemetry_timestamp_and_duration(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed")
        if not (UI_DIR / "node_modules" / "esbuild").exists():
            self.skipTest("ui/node_modules/esbuild is not installed")

        driver = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

const uiDir = process.env.UI_DIR;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

globalThis.window = { localStorage: { getItem: () => null, setItem: () => {} } };
Object.defineProperty(globalThis, "navigator", { value: { language: "en-US" }, configurable: true });
globalThis.document = { documentElement: { dataset: {} } };

const built = await esbuild.build({
  entryPoints: [path.join(uiDir, "src", "shared.ts")],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const mod = await import(`data:text/javascript;base64,${Buffer.from(built.outputFiles[0].text, "utf8").toString("base64")}`);
const { isQuotaFailureRecovered } = mod;

const nowMs = Date.now();
const startedIso = new Date(nowMs - 20_000).toISOString();
const rec = {
  call_id: "c1",
  timestamp: startedIso,
  date: startedIso.slice(0, 10),
  tool: "codex_run_task",
  status: "failed",
  model: "gpt-6.2-sol",
  reasoning_effort: "medium",
  sandbox: "workspace-write",
  cwd: "/repo",
  duration_ms: 10_000,
  prompt_preview: "fix",
  summary_preview: "",
  error: "CODEX_QUOTA_PAUSED: usage limit exceeded",
};
const endSec = Math.floor((Date.parse(startedIso) + 10_000) / 1000);

// Stale quota snapshot fetched before the failure finished (and <50% remaining, <300s old) -> NOT recovered
assert.equal(
  isQuotaFailureRecovered(rec, {
    available: true,
    mode: "chatgpt_official",
    ordinary_usage_allowed: true,
    primary: { used_percent: 60, remaining_percent: 40, window_minutes: 300 },
    fetched_at: endSec - 5,
  }),
  false,
);

// Fresh quota snapshot fetched at or after failure end -> recovered
assert.equal(
  isQuotaFailureRecovered(rec, {
    available: true,
    mode: "chatgpt_official",
    ordinary_usage_allowed: true,
    primary: { used_percent: 60, remaining_percent: 40, window_minutes: 300 },
    fetched_at: endSec + 1,
  }),
  true,
);
console.log(JSON.stringify({ ok: true }));
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", driver],
            cwd=str(REPO_ROOT),
            env={**dict(__import__("os").environ), "UI_DIR": str(UI_DIR)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")

    def test_hot_reload_chunk_validation_rejects_malformed_envelopes(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed")
        if not (UI_DIR / "node_modules" / "esbuild").exists():
            self.skipTest("ui/node_modules/esbuild is not installed")

        driver = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

const uiDir = process.env.UI_DIR;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

globalThis.window = { localStorage: { getItem: () => null, setItem: () => {} } };
Object.defineProperty(globalThis, "navigator", { value: { language: "en-US" }, configurable: true });
globalThis.document = { documentElement: { dataset: {} } };

const built = await esbuild.build({
  entryPoints: [path.join(uiDir, "src", "shared.ts")],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const mod = await import(`data:text/javascript;base64,${Buffer.from(built.outputFiles[0].text, "utf8").toString("base64")}`);
const { inspectHotReloadFirstChunk, assembleVerifiedHotReloadBundle, normalizeTelemetrySnapshot, normalizeSharedUserPrefs } = mod;

// 0. TelemetrySnapshot normalization handles truncated/partial tool results (missing history/active_calls/stats.by_model)
const normalizedSnap = normalizeTelemetrySnapshot({ structured_content_truncated: true });
assert.deepEqual(normalizedSnap.history, []);
assert.deepEqual(normalizedSnap.active_calls, []);
assert.deepEqual(normalizedSnap.stats.by_model, []);
assert.equal(normalizedSnap.stats.total_calls, 0);
assert.equal(normalizedSnap.defaults.default_model, null);

// 0b. TelemetrySnapshot normalization preserves v3 quality_summary, by_profile, and active_waves
const fullSnap = normalizeTelemetrySnapshot({
  active_waves: [{ wave_id: "w-1", aggregated: { completed_count: 1, total_count: 2 } }],
  stats: {
    total_calls: 4,
    quality_summary: { total_reviews: 2, first_pass_rate: 75, wave_calls: 1, top_blocker_categories: [] },
    by_profile: [{ profile_id: "software_engineering", calls: 4, completed: 4 }],
  },
});
assert.equal(fullSnap.stats.quality_summary?.first_pass_rate, 75);
assert.equal(fullSnap.stats.by_profile?.length, 1);
assert.equal(fullSnap.active_waves?.length, 1);

// 0c. normalizeSharedUserPrefs preserves has_policy_override and session_override_keys
const basePrefs = normalizeSharedUserPrefs({}, {
  codex_enabled: false,
  default_profile: "auto",
  collaboration_intensity: "standard",
  default_autonomy: "checkpoint",
  quota_elasticity: { enabled: false, mode: "balanced" },
  profile_model_overrides: {},
  mode: "auto",
  manual_model: "gpt-6.3-astra",
  manual_reasoning_effort: "medium",
  auto_primary_model: "gpt-6.3-astra",
  auto_review_model: "",
  auto_effort_by_stage: { plan: "high", execute: "high", review: "xhigh" },
  block_high_cost_models: false,
  orchestration_note: "",
  reset_credit_policy: { allow_model_auto_use: false, min_5h_remaining_percent: 10, min_weekly_remaining_percent: 20, max_hours_to_weekly_reset: 24, min_reset_credits_reserve: 0, scenarios: [] },
});
const toggleOnlyPrefs = normalizeSharedUserPrefs(
  { codex_enabled: true, has_session_override: true, has_policy_override: false, session_override_keys: ["codex_enabled"] },
  basePrefs,
);
assert.equal(toggleOnlyPrefs.has_session_override, true);
assert.equal(toggleOnlyPrefs.has_policy_override, false);
assert.deepEqual(toggleOnlyPrefs.session_override_keys, ["codex_enabled"]);

// 0d. resolveEffectiveStageSummary mirrors manual mode and red-zone quota elasticity trimming
const builtOrch = await esbuild.build({
  entryPoints: [path.join(uiDir, "src", "orchestration-ui.ts")],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const orchMod = await import(`data:text/javascript;base64,${Buffer.from(builtOrch.outputFiles[0].text, "utf8").toString("base64")}`);
const { resolveEffectiveStageSummary, FALLBACK_TWO_STAGE } = orchMod;
const manualSum = resolveEffectiveStageSummary(
  { ...basePrefs, mode: "manual", manual_model: "gpt-6.3-astra", manual_reasoning_effort: "max" },
  FALLBACK_TWO_STAGE,
  null,
);
assert.equal(manualSum.isManual, true);
assert.equal(manualSum.design, "max");
assert.equal(manualSum.develop, "max");
assert.equal(manualSum.verify, "max");
const redTrimSum = resolveEffectiveStageSummary(
  { ...basePrefs, mode: "auto", quota_elasticity: { enabled: true, mode: "conservative" } },
  FALLBACK_TWO_STAGE,
  { available: true, primary: { remaining_percent: 10 }, secondary: { remaining_percent: 50 } },
);
assert.equal(redTrimSum.isElasticTrimmed, true);
assert.equal(redTrimSum.design, "low");
assert.equal(redTrimSum.develop, "low");
assert.equal(redTrimSum.verify, "medium");

// 0e. persistent negative step matches backend routing.py (_step_effort -> xhigh in both amber and red)
const persistentWf = {
  ...FALLBACK_TWO_STAGE,
  delivery: { ...FALLBACK_TWO_STAGE.delivery, review_codex_effort: "persistent" },
};
const amberPers = resolveEffectiveStageSummary(
  { ...basePrefs, mode: "auto", quota_elasticity: { enabled: true, mode: "balanced" } },
  persistentWf,
  { available: true, primary: { remaining_percent: 40 }, secondary: { remaining_percent: 60 } },
);
assert.equal(amberPers.verify, "xhigh");
const redPers = resolveEffectiveStageSummary(
  { ...basePrefs, mode: "auto", quota_elasticity: { enabled: true, mode: "conservative" } },
  persistentWf,
  { available: true, primary: { remaining_percent: 10 }, secondary: { remaining_percent: 60 } },
);
assert.equal(redPers.verify, "xhigh");

const validBody = "export const ok = true;\n" + "//".repeat(600);

// 1. Reject non-zero first chunk_index
assert.deepEqual(
  inspectHotReloadFirstChunk({ ok: true, build_hash: "abc123def456", chunk_index: 1, total_chunks: 2, chunk: validBody }, "oldhash"),
  { status: "invalid" },
);
assert.deepEqual(
  assembleVerifiedHotReloadBundle({ ok: true, build_hash: "abc123def456", chunk_index: 1, total_chunks: 1, chunk: validBody }, []),
  { ok: false },
);

// 2. Reject missing or zero total_chunks
assert.deepEqual(
  inspectHotReloadFirstChunk({ ok: true, build_hash: "abc123def456", chunk_index: 0, total_chunks: 0, chunk: validBody }, "oldhash"),
  { status: "invalid" },
);
assert.deepEqual(
  inspectHotReloadFirstChunk({ ok: true, build_hash: "abc123def456", chunk_index: 0, chunk: validBody }, "oldhash"),
  { status: "invalid" },
);

// 3. Up-to-date short-circuit only after valid chunk 0 envelope
assert.deepEqual(
  inspectHotReloadFirstChunk({ ok: true, build_hash: "samehash", chunk_index: 0, total_chunks: 2, chunk: "part0" }, "samehash"),
  { status: "up_to_date", buildHash: "samehash" },
);

// 4. Reject mismatched hash / wrong subsequent index / short total payload
assert.deepEqual(
  assembleVerifiedHotReloadBundle(
    { ok: true, build_hash: "newhash", chunk_index: 0, total_chunks: 2, chunk: validBody.slice(0, 600) },
    [{ ok: true, build_hash: "otherhash", chunk_index: 1, total_chunks: 2, chunk: validBody.slice(600) }],
  ),
  { ok: false },
);
assert.deepEqual(
  assembleVerifiedHotReloadBundle(
    { ok: true, build_hash: "newhash", chunk_index: 0, total_chunks: 2, chunk: validBody.slice(0, 600) },
    [{ ok: true, build_hash: "newhash", chunk_index: 2, total_chunks: 2, chunk: validBody.slice(600) }],
  ),
  { ok: false },
);
assert.deepEqual(
  assembleVerifiedHotReloadBundle(
    { ok: true, build_hash: "newhash", chunk_index: 0, total_chunks: 1, chunk: "console.log(1);" },
    [],
  ),
  { ok: false },
);

// 5. Accept complete, consistent multi-chunk payload
const assembled = assembleVerifiedHotReloadBundle(
  { ok: true, build_hash: "newhash", chunk_index: 0, total_chunks: 2, chunk: validBody.slice(0, 600) },
  [{ ok: true, build_hash: "newhash", chunk_index: 1, total_chunks: 2, chunk: validBody.slice(600) }],
);
assert.equal(assembled.ok, true);
assert.equal(assembled.buildHash, "newhash");
assert.equal(assembled.code, validBody);
console.log(JSON.stringify({ ok: true }));
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", driver],
            cwd=str(REPO_ROOT),
            env={**dict(__import__("os").environ), "UI_DIR": str(UI_DIR)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")

    def test_codex_quota_availability_respects_pins_without_suppressing_chat_context(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed")
        if not (UI_DIR / "node_modules" / "esbuild").exists():
            self.skipTest("ui/node_modules/esbuild is not installed")

        driver = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

const uiDir = process.env.UI_DIR;
const srcPath = process.env.CONTEXT_SYNC_SRC;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

const built = await esbuild.build({
  entryPoints: [srcPath],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const mod = await import(`data:text/javascript;base64,${Buffer.from(built.outputFiles[0].text, "utf8").toString("base64")}`);
const { isCodexQuotaKnownUnavailable, decideModelContextAction } = mod;

const now = 2_000_000_000;
const future = now + 3600;
const past = now - 60;

// 1. Single active account weekly exhausted with future reset -> known unavailable
assert.equal(
  isCodexQuotaKnownUnavailable({
    nowSec: now,
    thresholdPct: 5,
    pool: {
      accounts: [
        { id: "default", enabled: true, is_active: true, primary_remaining_percent: 100, secondary_remaining_percent: 0, secondary_resets_at: future },
      ],
    },
    quota: {
      available: true,
      account_id: "default",
      primary: { remaining_percent: 100, resets_at: future },
      secondary: { remaining_percent: 0, resets_at: future },
    },
  }),
  true,
);

// 2. Reset timestamp already passed -> NOT locked out
assert.equal(
  isCodexQuotaKnownUnavailable({
    nowSec: now,
    thresholdPct: 5,
    pool: {
      accounts: [
        { id: "default", enabled: true, is_active: true, primary_remaining_percent: 0, secondary_remaining_percent: 0, resets_at: past, secondary_resets_at: past },
      ],
    },
  }),
  false,
);

// 3. Adding a second account with quota (or unchecked new account) immediately lifts lockout
assert.equal(
  isCodexQuotaKnownUnavailable({
    nowSec: now,
    thresholdPct: 5,
    pool: {
      accounts: [
        { id: "default", enabled: true, is_active: true, primary_remaining_percent: 0, secondary_remaining_percent: 0, secondary_resets_at: future },
        { id: "acc-2", enabled: true, is_active: false, primary_remaining_percent: 90, secondary_remaining_percent: 80, resets_at: future, secondary_resets_at: future },
      ],
    },
  }),
  false,
);
assert.equal(
  isCodexQuotaKnownUnavailable({
    nowSec: now,
    thresholdPct: 5,
    pool: {
      accounts: [
        { id: "default", enabled: true, is_active: true, primary_remaining_percent: 0, secondary_remaining_percent: 0, secondary_resets_at: future },
        { id: "acc-new", enabled: true, is_active: false, primary_remaining_percent: null, secondary_remaining_percent: null },
      ],
    },
  }),
  false,
);

// 4. API key mode is never locked out
assert.equal(
  isCodexQuotaKnownUnavailable({
    nowSec: now,
    quota: { available: true, mode: "api_key", secondary: { remaining_percent: 0, resets_at: future } },
  }),
  false,
);

// 5. Pinned sessions never rotate; only matching live data overrides the pool snapshot.
const active = { id: "default", is_active: true, primary_remaining_percent: 90 };
const pinned = { id: "acc-2", is_active: false, primary_remaining_percent: 90 };
const exhausted = { primary_remaining_percent: 0, resets_at: future };
const paused = { paused: true, resets_at: future };
const pinInput = { nowSec: now, pinnedAccountId: " acc-2 ", pool: { accounts: [active, pinned] } };
assert.equal(isCodexQuotaKnownUnavailable({
  ...pinInput,
  quota: { account_id: pinned.id, quota_guard: { ...paused, can_rotate: true } },
}), true);
assert.equal(isCodexQuotaKnownUnavailable({
  ...pinInput,
  quota: { account_id: pinned.id, available: true, primary: { remaining_percent: 0, resets_at: future } },
}), true);
assert.equal(isCodexQuotaKnownUnavailable({
  ...pinInput,
  pool: { accounts: [{ ...active, ...exhausted }, pinned] },
  quota: { account_id: active.id, available: true, primary: { remaining_percent: 0 }, quota_guard: paused },
}), false);

// A pinned guard cannot exhaust the healthy global active account.
const pool = { accounts: [active, { ...pinned, ...exhausted }] };
assert.equal(isCodexQuotaKnownUnavailable({ nowSec: now, pool, pinnedAccountId: pinned.id }), true);
assert.equal(isCodexQuotaKnownUnavailable({
  nowSec: now, pool, quota: { account_id: pinned.id, quota_guard: paused },
}), false);
for (const accounts of [[], [{ ...pinned, enabled: false, ...exhausted }]]) {
  assert.equal(isCodexQuotaKnownUnavailable({
    ...pinInput, pool: { accounts }, quota: { account_id: pinned.id, quota_guard: paused },
  }), false);
}

// 6. Quota unavailability is informational and does not suppress context attachments.
const sessionKey = "0933734b-32bf-4b26-93a6-5c3ecc2582db";
const base = {
  hostBoundSessionKey: sessionKey,
  prefs: {
    session_key: sessionKey,
    has_session_override: true,
    codex_enabled: true,
    delegation_strategy: "balanced",
    orchestration_note: "",
  },
  pendingConfigSync: {
    sessionKey,
    baseline: { codex_enabled: false, delegation_strategy: "balanced", orchestration_note: "" },
  },
  hasAgyAlert: false,
  hasCodexGuardPaused: false,
  hasQuotaDecisions: false,
  codexQuotaUnavailable: true,
};
assert.deepEqual(decideModelContextAction(base), { kind: "attach", reason: "pending_config", key: sessionKey });
assert.deepEqual(
  decideModelContextAction({ ...base, hostBoundSessionKey: "conv-temp123456", prefs: { ...base.prefs, session_key: "conv-temp123456" } }),
  { kind: "attach", reason: "temp_override", key: "conv-temp123456" },
);
assert.deepEqual(
  decideModelContextAction({ ...base, hostBoundSessionKey: null }),
  { kind: "empty" },
);
for (const alert of ["hasCodexGuardPaused", "hasQuotaDecisions", "hasAgyAlert"]) {
  assert.deepEqual(
    decideModelContextAction({ ...base, pendingConfigSync: null, [alert]: true }),
    { kind: "attach", reason: "quota_alert", key: sessionKey },
  );
}
// Even with no paused guard, no pending config, and no AGY alert, codexQuotaUnavailable=true
// attaches quota_alert when Codex is enabled (so codex_quota=unavailable reaches the model),
// while remaining silent when Codex is disabled.
assert.deepEqual(
  decideModelContextAction({ ...base, pendingConfigSync: null }),
  { kind: "attach", reason: "quota_alert", key: sessionKey },
);
assert.deepEqual(
  decideModelContextAction({
    ...base,
    pendingConfigSync: null,
    prefs: { ...base.prefs, codex_enabled: false },
  }),
  { kind: "empty" },
);
console.log(JSON.stringify({ ok: true }));
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", driver],
            cwd=str(REPO_ROOT),
            env={**dict(__import__("os").environ), "UI_DIR": str(UI_DIR), "CONTEXT_SYNC_SRC": str(CONTEXT_SYNC_SRC)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")

        # Verify sidebar.ts preserves persisted paused guards when available=false,
        # clears stale pinned bindings across session switches, and never rotates pinned accounts.
        sidebar_src = (UI_DIR / "src" / "sidebar.ts").read_text(encoding="utf-8")
        self.assertIn("function getMatchedCodexQuotaSnapshot()", sidebar_src)
        self.assertIn("const matchedQ = getMatchedCodexQuotaSnapshot();", sidebar_src)
        self.assertIn("codex_quota=unavailable", sidebar_src)
        self.assertIn("!isPinnedBinding && guard.can_rotate", sidebar_src)
        self.assertIn("!isPinnedBinding && Boolean(g.can_rotate || disp?.action_required === \"wait_rotation\")", sidebar_src)
        self.assertIn("if (accountPoolData?.account_binding)", sidebar_src)
        self.assertIn("const snapshotCompatibleWithBinding =", sidebar_src)
        self.assertIn("const isEnabled = prefsData.codex_enabled === true;", sidebar_src)
        self.assertNotIn("prefsData.codex_enabled === true && !quotaUnavailable", sidebar_src)

    def test_toast_always_auto_dismisses_and_orb_resolves_handback_and_waiting_states(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed")
        if not (UI_DIR / "node_modules" / "esbuild").exists():
            self.skipTest("ui/node_modules/esbuild is not installed")

        driver = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

const uiDir = process.env.UI_DIR;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

const timers = [];
let nextTimerId = 1;
const elements = new Map();

globalThis.window = {
  localStorage: { getItem: () => null, setItem: () => {} },
  setTimeout: (fn, ms) => {
    const id = nextTimerId++;
    timers.push({ id, fn, ms, cleared: false });
    return id;
  },
  clearTimeout: (id) => {
    const found = timers.find((t) => t.id === id);
    if (found) found.cleared = true;
  },
};
Object.defineProperty(globalThis, "navigator", { value: { language: "zh-CN" }, configurable: true });
globalThis.document = {
  documentElement: { dataset: {} },
  getElementById: (id) => elements.get(id) || null,
  createElement: (tag) => {
    const classes = new Set();
    const listeners = {};
    const el = {
      tagName: tag.toUpperCase(),
      id: "",
      hidden: false,
      textContent: "",
      classList: {
        toggle: (cls, force) => {
          if (force) classes.add(cls);
          else classes.delete(cls);
        },
        contains: (cls) => classes.has(cls),
      },
      setAttribute: () => {},
      addEventListener: (ev, cb) => {
        listeners[ev] = cb;
      },
      click: () => listeners.click?.(),
    };
    return el;
  },
  body: {
    append: (el) => {
      if (el.id) elements.set(el.id, el);
    },
  },
};

const builtShared = await esbuild.build({
  entryPoints: [path.join(uiDir, "src", "shared.ts")],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const sharedMod = await import(`data:text/javascript;base64,${Buffer.from(builtShared.outputFiles[0].text, "utf8").toString("base64")}`);
const builtOrb = await esbuild.build({
  entryPoints: [path.join(uiDir, "src", "particle-orb.ts")],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const orbMod = await import(`data:text/javascript;base64,${Buffer.from(builtOrb.outputFiles[0].text, "utf8").toString("base64")}`);

// 1. Error/warning toast (second arg = true) MUST still schedule auto-dismiss timer and support click-to-dismiss
sharedMod.showToast("当前所有 Codex 账号均无可用额度", true);
const toastEl = elements.get("fg-toast");
assert.ok(toastEl);
assert.equal(toastEl.hidden, false);
assert.equal(toastEl.classList.contains("is-error"), true);
const activeTimers = timers.filter((t) => !t.cleared);
assert.equal(activeTimers.length, 1);
assert.equal(activeTimers[0].ms, 4200);
activeTimers[0].fn();
assert.equal(toastEl.hidden, true);

// Click dismisses immediately and clears timer
sharedMod.showToast("普通提示", false);
assert.equal(toastEl.hidden, false);
assert.equal(toastEl.classList.contains("is-error"), false);
toastEl.click();
assert.equal(toastEl.hidden, true);

// 2. Orb resolves handed_back and waiting_reset states distinctly from failed
assert.equal(orbMod.resolveOrbPhase(false, "handed_back", []), "handed_back");
assert.equal(orbMod.resolveOrbPhase(false, "waiting_reset", []), "waiting_reset");
assert.equal(orbMod.resolveOrbPhase(false, "completed", []), "completed");
assert.equal(orbMod.resolveOrbPhase(false, "failed", []), "failed");

// 3. Exhausted quota throttles auto-refresh to 15m silent-reset probes until recorded reset arrives
const nowSec = 1_800_000_000;
const weeklyExhaustedFuture = {
  available: true,
  fetched_at: nowSec - 600,
  primary: { remaining_percent: 52, used_percent: 48, resets_at: nowSec - 60 },
  secondary: { remaining_percent: 0, used_percent: 100, resets_at: nowSec + 3600 },
};
assert.equal(sharedMod.shouldAutoRefreshQuota(weeklyExhaustedFuture, nowSec), false);
assert.equal(sharedMod.isQuotaResetPassed(weeklyExhaustedFuture, nowSec), false);

// Once 15m probe interval elapses, auto-refresh wakes up to detect unannounced silent resets
const weeklyProbeDue = {
  ...weeklyExhaustedFuture,
  fetched_at: nowSec - 905,
};
assert.equal(sharedMod.shouldAutoRefreshQuota(weeklyProbeDue, nowSec), true);
assert.equal(sharedMod.isQuotaResetPassed(weeklyProbeDue, nowSec), false);

// Backend-provided next_auto_refresh_at is honored as single source of truth
const backendHintedFuture = {
  ...weeklyProbeDue,
  next_auto_refresh_at: nowSec + 120,
};
assert.equal(sharedMod.shouldAutoRefreshQuota(backendHintedFuture, nowSec), false);
assert.equal(sharedMod.shouldAutoRefreshQuota(backendHintedFuture, nowSec + 120), true);

const weeklyResetArrived = {
  ...weeklyExhaustedFuture,
  secondary: { remaining_percent: 0, used_percent: 100, resets_at: nowSec - 5 },
};
assert.equal(sharedMod.shouldAutoRefreshQuota(weeklyResetArrived, nowSec), true);
assert.equal(sharedMod.isQuotaResetPassed(weeklyResetArrived, nowSec), true);

const fiveHExhaustedFuture = {
  available: true,
  fetched_at: nowSec - 600,
  primary: { remaining_percent: 0, used_percent: 100, resets_at: nowSec + 1800 },
  secondary: { remaining_percent: 45, used_percent: 55, resets_at: nowSec + 86400 },
};
assert.equal(sharedMod.shouldAutoRefreshQuota(fiveHExhaustedFuture, nowSec), false);
assert.equal(sharedMod.isQuotaResetPassed(fiveHExhaustedFuture, nowSec), false);
assert.equal(sharedMod.shouldAutoRefreshQuota({ ...fiveHExhaustedFuture, fetched_at: nowSec - 905 }, nowSec), true);

const healthyQuota = {
  available: true,
  fetched_at: nowSec - 600,
  primary: { remaining_percent: 52, used_percent: 48, resets_at: nowSec + 1800 },
  secondary: { remaining_percent: 45, used_percent: 55, resets_at: nowSec + 86400 },
};
assert.equal(sharedMod.shouldAutoRefreshQuota(healthyQuota, nowSec), true);
console.log(JSON.stringify({ ok: true }));
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", driver],
            cwd=str(REPO_ROOT),
            env={**dict(__import__("os").environ), "UI_DIR": str(UI_DIR)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")

    def test_minimal_profile_creator_pill_composes_without_auto_sending(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed")
        if not (UI_DIR / "node_modules" / "esbuild").exists():
            self.skipTest("ui/node_modules/esbuild is not installed")

        driver = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

const uiDir = process.env.UI_DIR;
const srcPath = process.env.CONTEXT_SYNC_SRC;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

const built = await esbuild.build({
  entryPoints: [srcPath],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const mod = await import(
  `data:text/javascript;base64,${Buffer.from(built.outputFiles[0].text, "utf8").toString("base64")}`
);

const {
  PROFILE_CREATOR_SLASH_COMMAND,
  composeModelContextBlocks,
  decideModelContextAction,
  isProfileCreatorDraftActive,
} = mod;

assert.equal(PROFILE_CREATOR_SLASH_COMMAND, "/codex-profile");

const sessionKey = "a2db80b1-850d-4389-b698-d0890d4a0d2a";
const otherSessionKey = "11111111-2222-3333-4444-555555555555";
const oneLinePrompt = "/codex-profile — 请读取并执行 codex-profile 技能，结合用户本条消息补充的需求创建或微调领域画像。";
const profBlock = { label: PROFILE_CREATOR_SLASH_COMMAND, text: oneLinePrompt };

// 1. Minimal pill keeps "/codex-profile" label + single-line skill directive, and survives empty background polls.
const onlyProfile = composeModelContextBlocks({
  systemDecision: { kind: "empty" },
  systemBlock: null,
  profileCreatorDraft: { sessionKey },
  currentSessionKey: sessionKey,
  profileCreatorBlock: profBlock,
});
assert.equal(onlyProfile.kind, "sync");
assert.equal(onlyProfile.blocks.length, 1);
assert.equal(onlyProfile.blocks[0]._meta["com.google.antigravity/ui"].label, "/codex-profile");
assert.equal(onlyProfile.blocks[0].text, oneLinePrompt);
assert.equal(onlyProfile.blocks[0].text.includes("\n"), false);
assert.equal(onlyProfile.key, sessionKey);

// 2. Coexists cleanly with active system pill (Session / Quota Alert) without clobbering either.
const bothPills = composeModelContextBlocks({
  systemDecision: { kind: "attach", reason: "quota_alert", key: sessionKey },
  systemBlock: { reason: "quota_alert", label: "AGY-Codex 配额提醒", text: "[Codex Quota Alert]" },
  profileCreatorDraft: { sessionKey },
  currentSessionKey: sessionKey,
  profileCreatorBlock: profBlock,
});
assert.equal(bothPills.kind, "sync");
assert.equal(bothPills.blocks.length, 2);
assert.equal(bothPills.blocks[0]._meta["com.google.antigravity/ui"].label, "AGY-Codex 配额提醒");
assert.equal(bothPills.blocks[1]._meta["com.google.antigravity/ui"].label, "/codex-profile");

// 3. Stale system decision WITHOUT draft stays skip_stale; WITH active draft still attaches "/codex-profile".
assert.deepEqual(
  composeModelContextBlocks({
    systemDecision: { kind: "skip_stale" },
    systemBlock: null,
    profileCreatorDraft: null,
    currentSessionKey: sessionKey,
    profileCreatorBlock: profBlock,
  }),
  { kind: "skip_stale" },
);
const staleWithDraft = composeModelContextBlocks({
  systemDecision: { kind: "skip_stale" },
  systemBlock: null,
  profileCreatorDraft: { sessionKey },
  currentSessionKey: sessionKey,
  profileCreatorBlock: profBlock,
});
assert.equal(staleWithDraft.kind, "sync");
assert.equal(staleWithDraft.blocks.length, 1);
assert.equal(staleWithDraft.blocks[0].text, oneLinePrompt);

// 4. A paused guard still attaches alongside the session's "/codex-profile" draft.
assert.equal(isProfileCreatorDraftActive({ sessionKey }, otherSessionKey), false);
assert.equal(isProfileCreatorDraftActive({ sessionKey: null }, null), true);
const unavailableSys = decideModelContextAction({
  hostBoundSessionKey: sessionKey,
  prefs: { session_key: sessionKey, has_session_override: true, codex_enabled: true },
  pendingConfigSync: null,
  hasAgyAlert: false,
  hasCodexGuardPaused: true,
  hasQuotaDecisions: false,
  codexQuotaUnavailable: true,
});
assert.deepEqual(unavailableSys, { kind: "attach", reason: "quota_alert", key: sessionKey });
const quotaUnavailableWithDraft = composeModelContextBlocks({
  systemDecision: unavailableSys,
  systemBlock: { reason: "quota_alert", label: "AGY-Codex 配额提醒", text: "[Codex Quota Alert]" },
  profileCreatorDraft: { sessionKey },
  currentSessionKey: sessionKey,
  profileCreatorBlock: profBlock,
});
assert.equal(quotaUnavailableWithDraft.kind, "sync");
assert.equal(quotaUnavailableWithDraft.blocks.length, 2);
assert.equal(quotaUnavailableWithDraft.blocks[0].text, "[Codex Quota Alert]");
assert.equal(quotaUnavailableWithDraft.blocks[1].text, oneLinePrompt);

console.log(JSON.stringify({ ok: true }));
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", driver],
            cwd=str(REPO_ROOT),
            env={**dict(__import__("os").environ), "UI_DIR": str(UI_DIR), "CONTEXT_SYNC_SRC": str(CONTEXT_SYNC_SRC)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")

        sidebar_src = (UI_DIR / "src" / "sidebar.ts").read_text(encoding="utf-8")
        marker = 'if (button.dataset.profOpenCreator === "sidebar") {'
        idx = sidebar_src.find(marker)
        self.assertNotEqual(idx, -1, "sidebar profile creator handler missing")
        block = sidebar_src[idx : idx + 1100]
        self.assertIn("caps?.updateModelContext", block)
        self.assertIn("syncConversationContext", block)
        self.assertNotIn("app.sendMessage", block)
        self.assertIn('t("profContextPrompt")', sidebar_src)

    def test_reset_credit_center_controller_mixed_save_and_auto_resume_writeback(self) -> None:
        sidebar_src = (UI_DIR / "src" / "sidebar.ts").read_text(encoding="utf-8")
        dash_src = (UI_DIR / "src" / "dashboard.ts").read_text(encoding="utf-8")
        rc_src = (UI_DIR / "src" / "reset-credit-center.ts").read_text(encoding="utf-8")

        # 1. Both surfaces delegate to shared ResetCreditCenterController with zero duplicated redeem handlers.
        self.assertIn("new ResetCreditCenterController(", sidebar_src)
        self.assertIn("new ResetCreditCenterController(", dash_src)
        self.assertNotIn("async function redeemResetCredit(", sidebar_src)
        self.assertNotIn("async function redeemDashboardResetCredit(", dash_src)

        # 2. Both accountOnly save branches write back account_auto_resume_after_switch and preserve unsaved policy drafts.
        for label, src in (("sidebar.ts", sidebar_src), ("dashboard.ts", dash_src)):
            self.assertIn("prefsData.account_auto_resume_after_switch = normalized.account_auto_resume_after_switch", src, label)
            self.assertIn("draftPrefs.account_auto_resume_after_switch = normalized.account_auto_resume_after_switch", src, label)
            self.assertIn("options.overwritePolicyDraft", src, label)

        # 3. Auto-use toggle in shared controller spreads saved.reset_credit_policy (never unsaved draft scenarios/reserve),
        #    and redemption forwards expected_account_fingerprint captured at confirmation time.
        self.assertIn("...saved.reset_credit_policy,", rc_src)
        self.assertIn("overwritePolicyDraft: false", rc_src)
        self.assertIn("expected_account_fingerprint", rc_src)
        self.assertIn("confirmAccountFingerprint", rc_src)


if __name__ == "__main__":
    unittest.main()
