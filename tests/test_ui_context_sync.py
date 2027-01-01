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

        # 2. Both accountOnly save branches write back account_rotation_enabled (and omit retired auto_resume) while preserving unsaved policy drafts.
        for label, src in (("sidebar.ts", sidebar_src), ("dashboard.ts", dash_src)):
            self.assertIn("prefsData.account_rotation_enabled = normalized.account_rotation_enabled", src, label)
            self.assertIn("draftPrefs.account_rotation_enabled = normalized.account_rotation_enabled", src, label)
            self.assertNotIn("account_auto_resume_after_switch", src, label)
            self.assertIn("options.overwritePolicyDraft", src, label)

        # 3. Auto-use toggle in shared controller spreads saved.reset_credit_policy (never unsaved draft scenarios/reserve),
        #    and redemption forwards expected_account_fingerprint captured at confirmation time.
        self.assertIn("...saved.reset_credit_policy,", rc_src)
        self.assertIn("overwritePolicyDraft: false", rc_src)
        self.assertIn("expected_account_fingerprint", rc_src)
        self.assertIn("confirmAccountFingerprint", rc_src)

    def test_tibo_reset_timeline_rendering_and_multi_account_summary(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is required to execute UI renderer tests")
        shared_src = UI_DIR / "src" / "shared.ts"
        driver = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

const uiDir = process.env.UI_DIR;
const srcPath = process.env.SHARED_SRC;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

globalThis.window = { localStorage: { getItem: () => null, setItem: () => {} } };
globalThis.document = { documentElement: { lang: "zh" } };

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
  createTiboSyncCoordinator,
  formatTiboAccountSummary,
  renderTiboInsightsCard,
  renderTiboResetTimelineStrip,
} = mod;

// 1. Disabled monitor hides compact timeline strip even when cached recent_resets exist.
const nowSec = Math.floor(Date.now() / 1000);
const disabledHtml = renderTiboResetTimelineStrip({
  enabled: false,
  handle: "thsottiaux",
  display_name: "Tibo",
  profile_url: "https://x.com/thsottiaux",
  ok: true,
  has_alert: false,
  recent_resets: [{ id: "1", source: "official_post", reset_at: nowSec - 3600 }],
}, { compact: true });
assert.equal(disabledHtml, "");

// 2. Enabled with zero resets renders empty in compact mode and empty-hint in non-compact mode.
const emptyCompact = renderTiboResetTimelineStrip({
  enabled: true,
  handle: "thsottiaux",
  display_name: "Tibo",
  profile_url: "https://x.com/thsottiaux",
  ok: true,
  has_alert: false,
  recent_resets: [],
}, { compact: true });
assert.equal(emptyCompact, "");
const emptyFull = renderTiboResetTimelineStrip({
  enabled: true,
  handle: "thsottiaux",
  display_name: "Tibo",
  profile_url: "https://x.com/thsottiaux",
  ok: true,
  has_alert: false,
  recent_resets: [],
}, { compact: false });
assert.ok(emptyFull.includes("tibo-tl-empty"));

// 2b. True single-node timeline (upcoming plan only, zero history) & zero-span (reset_at === nowSec).
const planOnlyHtml = renderTiboResetTimelineStrip({
  enabled: true,
  handle: "thsottiaux",
  display_name: "Tibo",
  profile_url: "https://x.com/thsottiaux",
  ok: true,
  has_alert: true,
  active_plan: {
    id: "p1", url: "https://x.com/thsottiaux/status/1", text: "Reset in 2h",
    published_at: nowSec - 60, scheduled_at: nowSec + 7200,
    time_precision: "exact", scope: "global", dismissed: false,
  },
  recent_resets: [],
}, { compact: true });
assert.ok(planOnlyHtml.includes("is-plan"));
assert.ok(planOnlyHtml.includes("left:50.00%"));
assert.ok(!planOnlyHtml.includes("NaN"));

const zeroSpanHtml = renderTiboResetTimelineStrip({
  enabled: true,
  handle: "thsottiaux",
  display_name: "Tibo",
  profile_url: "https://x.com/thsottiaux",
  ok: true,
  has_alert: false,
  recent_resets: [{ id: "off0", source: "official_post", reset_at: nowSec, label: "Reset landed" }],
}, { compact: true });
assert.ok(zeroSpanHtml.includes("tibo-tl-strip"));
assert.ok(!zeroSpanHtml.includes("NaN"));

// 2c. Single historical reset + Now node renders cleanly without NaN positions.
const singleHtml = renderTiboResetTimelineStrip({
  enabled: true,
  handle: "thsottiaux",
  display_name: "Tibo",
  profile_url: "https://x.com/thsottiaux",
  ok: true,
  has_alert: false,
  recent_resets: [{ id: "off1", source: "official_post", reset_at: nowSec - 7200, label: "Reset landed" }],
}, { compact: true });
assert.ok(singleHtml.includes("tibo-tl-strip"));
assert.ok(!singleHtml.includes("NaN"));
assert.ok(singleHtml.includes("is-official"));
assert.ok(singleHtml.includes("is-now"));

// 3. Multi-point timeline & insights card escape labels, sanitize URLs, and show intervals.
const payload = {
  enabled: true,
  handle: "thsottiaux",
  display_name: "Tibo",
  profile_url: "https://x.com/thsottiaux",
  ok: true,
  has_alert: false,
  recent_resets: [
    {
      id: "off-new",
      source: "official_post",
      reset_at: nowSec - 3600 * 6,
      label: "Enjoy a full usage reset",
      url: "https://x.com/thsottiaux/status/123",
      interval_hours_from_prev: 73.6,
    },
    {
      id: "inf-2",
      source: "inferred_quota",
      reset_at: nowSec - 3600 * 80,
      window_start_at: nowSec - 3600 * 82,
      account_id: "acc1",
      account_label: "<script>bad</script>",
      account_count: 2,
      prev_weekly_remaining_percent: 62,
      curr_weekly_remaining_percent: 100,
      interval_hours_from_prev: 19.9,
    },
    {
      id: "off-old",
      source: "official_post",
      reset_at: nowSec - 3600 * 100,
      is_estimated_deadline: true,
      label: "Second reset landing tomorrow by 4pm PST",
      url: "javascript:alert(1)",
      interval_hours_from_prev: null,
    },
  ],
};
const multiStrip = renderTiboResetTimelineStrip(payload, { compact: true });
assert.ok(multiStrip.includes("is-official"));
assert.ok(multiStrip.includes("is-silent"));
assert.ok(multiStrip.includes("is-estimated"));
assert.ok(!multiStrip.includes("<script>bad</script>"));
assert.ok(multiStrip.includes("&lt;script&gt;bad&lt;/script&gt;"));

const cardHtml = renderTiboInsightsCard(payload);
assert.ok(cardHtml.includes("tibo-hist-list"));
assert.ok(cardHtml.includes("https://x.com/thsottiaux/status/123"));
assert.ok(!cardHtml.includes("javascript:alert(1)"));
assert.ok(cardHtml.includes("3.1d"));
assert.ok(cardHtml.includes("19.9h"));

const multiLabel = formatTiboAccountSummary({ account_id: "a", account_label: "Work", account_count: 2 });
assert.ok(multiLabel.includes("Work"));
assert.ok(multiLabel.includes("2"));

// 4. Promise-controlled concurrency tests for createTiboSyncCoordinator:
// 4a. Single dismiss overlapping an in-flight fetchStatus(true): dismiss resolves first with stale snapshot,
//     in-flight fetchStatus resolves later with fresh announcement and is discarded by seq -> MUST trigger convergence fetch.
function deferred() {
  let resolve;
  const promise = new Promise((r) => { resolve = r; });
  return { promise, resolve };
}
{
  const statusCalls = [];
  const dismissCalls = [];
  let latest = null;
  const s1 = deferred();
  const s2 = deferred();
  const d1 = deferred();
  const coord = createTiboSyncCoordinator({
    callStatus: (force) => {
      statusCalls.push(force);
      return statusCalls.length === 1 ? s1.promise : s2.promise;
    },
    callDismiss: (id) => {
      dismissCalls.push(id);
      return d1.promise;
    },
    onData: (data) => { latest = data; },
  });
  const pFetch = coord.fetchStatus(true);
  const pDismiss = coord.dismiss("alert-1");
  d1.resolve({ enabled: true, ok: true, has_alert: false, source: "stale-after-dismiss" });
  await pDismiss;
  assert.equal(latest.source, "stale-after-dismiss");
  assert.equal(statusCalls.length, 1);
  s1.resolve({ enabled: true, ok: true, has_alert: true, source: "fresh-discarded-by-seq" });
  await pFetch;
  assert.equal(statusCalls.length, 2, "must fire converging status refresh after overlap settles");
  s2.resolve({ enabled: true, ok: true, has_alert: true, source: "converged-final" });
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(latest.source, "converged-final");
}

// 4b. In-flight fetchStatus + two overlapping dismissals resolving out of order (B before A) -> converges to final state.
{
  const statusCalls = [];
  let latest = null;
  const s1 = deferred();
  const s2 = deferred();
  const dA = deferred();
  const dB = deferred();
  const coord = createTiboSyncCoordinator({
    callStatus: (force) => {
      statusCalls.push(force);
      return statusCalls.length === 1 ? s1.promise : s2.promise;
    },
    callDismiss: (id) => (id === "A" ? dA.promise : dB.promise),
    onData: (data) => { latest = data; },
  });
  const pFetch = coord.fetchStatus(false);
  const pA = coord.dismiss("A");
  const pB = coord.dismiss("B");
  dB.resolve({ enabled: true, ok: true, has_alert: true, source: "B-still-has-A" });
  await pB;
  dA.resolve({ enabled: true, ok: true, has_alert: false, source: "A-discarded-old-seq" });
  await pA;
  assert.equal(latest.source, "B-still-has-A");
  assert.equal(statusCalls.length, 1);
  s1.resolve({ enabled: true, ok: true, has_alert: true, source: "s1-discarded" });
  await pFetch;
  assert.equal(statusCalls.length, 2, "must fire converging status refresh once fetch + both dismissals finish");
  s2.resolve({ enabled: true, ok: true, has_alert: false, source: "converged-both-dismissed" });
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(latest.source, "converged-both-dismissed");
}

console.log(JSON.stringify({ ok: true }));
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", driver],
            cwd=str(REPO_ROOT),
            env={**dict(__import__("os").environ), "UI_DIR": str(UI_DIR), "SHARED_SRC": str(shared_src)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")

        # Verify sidebar delegates Tibo status & dismiss concurrency to createTiboSyncCoordinator.
        sidebar_src = (UI_DIR / "src" / "sidebar.ts").read_text(encoding="utf-8")
        self.assertIn("createTiboSyncCoordinator(", sidebar_src)
        self.assertIn("await tiboSync.fetchStatus(force);", sidebar_src)
        self.assertIn("await tiboSync.dismiss(button.dataset.tiboDismiss);", sidebar_src)

    def test_cross_platform_floating_tooltips_and_touch_popovers(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node binary not available")
        shared_src = UI_DIR / "src" / "shared.ts"
        orch_src = UI_DIR / "src" / "orchestration-ui.ts"
        driver = r"""
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";

const uiDir = process.env.UI_DIR;
const sharedPath = process.env.SHARED_SRC;
const orchPath = process.env.ORCH_SRC;
const require = createRequire(path.join(uiDir, "package.json"));
const esbuild = require("esbuild");

const builtShared = await esbuild.build({
  entryPoints: [sharedPath],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const sharedMod = await import(`data:text/javascript;base64,${Buffer.from(builtShared.outputFiles[0].text, "utf8").toString("base64")}`);

const builtOrch = await esbuild.build({
  entryPoints: [orchPath],
  bundle: true,
  format: "esm",
  write: false,
  target: ["es2022"],
});
const orchMod = await import(`data:text/javascript;base64,${Buffer.from(builtOrch.outputFiles[0].text, "utf8").toString("base64")}`);

const {
  createChartTooltipController,
  createFloatingTooltipController,
  createStepTipController,
  notifyFloatingOverlayOpen,
  renderHelpTip,
  renderTiboResetTimelineStrip,
  renderTiboLastResetBadge,
} = sharedMod;
const { helpTip } = orchMod;

// 1. Semantic markup verification (single shared renderHelpTip primitive).
assert.equal(helpTip.name, "renderHelpTip", "orchestration-ui helpTip must be the shared renderHelpTip primitive");
const helpHtml = renderHelpTip("Test help explanation");
assert.equal(helpTip("Test help explanation"), helpHtml, "helpTip output must match renderHelpTip identically");
assert.ok(helpHtml.startsWith("<button type=\"button\""), "helpTip must be a semantic button");
assert.ok(helpHtml.includes("aria-expanded=\"false\""));
assert.ok(helpHtml.includes("data-tip=\"Test help explanation\""));

const nowSec = Math.floor(Date.now() / 1000);
const tlHtml = renderTiboResetTimelineStrip({
  enabled: true,
  ok: true,
  recent_resets: [{ source: "official_post", reset_at: nowSec - 3600, label: "Reset!" }],
});
assert.ok(tlHtml.includes('role="group"'), "timeline track must use role=group instead of role=img");
assert.ok(tlHtml.includes('<button type="button" class="tibo-tl-node'), "timeline nodes must be semantic buttons");
assert.ok(tlHtml.includes('data-tip="'), "timeline nodes must use data-tip for cross-platform tooltips");

const badgeHtml = renderTiboLastResetBadge({
  enabled: true,
  ok: true,
  last_reset_at: nowSec - 3600,
  last_reset_source: "official_post",
});
assert.ok(badgeHtml.includes('data-tip="'), "last reset badge must use data-tip");

// 2. Minimal DOM harness for createFloatingTooltipController FSM tests.
class MockClassList {
  constructor() { this.set = new Set(); }
  add(...names) { names.forEach((n) => this.set.add(n)); }
  remove(...names) { names.forEach((n) => this.set.delete(n)); }
  toggle(name, force) {
    if (force === undefined) {
      if (this.set.has(name)) { this.set.delete(name); return false; }
      this.set.add(name); return true;
    }
    if (force) this.set.add(name); else this.set.delete(name);
    return Boolean(force);
  }
  contains(name) { return this.set.has(name); }
}

class MockElement {
  constructor(tag, attrs = {}, opts = {}) {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.attrs = new Map(Object.entries(attrs));
    this.classList = new MockClassList();
    if (attrs.class) attrs.class.split(/\s+/).filter(Boolean).forEach((c) => this.classList.add(c));
    this.parentNode = null;
    this.children = [];
    this.isConnected = opts.connected !== false;
    this.focusVisible = Boolean(opts.focusVisible);
    this.textContent = "";
    this.style = {};
    this.id = attrs.id || "";
    this._rect = opts.rect || { left: 100, top: 200, width: 20, height: 20, bottom: 220, right: 120 };
    this.scrollWidth = opts.scrollWidth ?? 100;
    this.clientWidth = opts.clientWidth ?? 100;
    this.scrollHeight = opts.scrollHeight ?? 20;
    this.clientHeight = opts.clientHeight ?? 20;
    this.offsetWidth = opts.offsetWidth ?? 180;
    this.offsetHeight = opts.offsetHeight ?? 60;
    this.dataset = {};
    for (const [k, v] of Object.entries(attrs)) {
      if (k.startsWith("data-")) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = String(v);
      }
    }
    this._listeners = new Map();
  }
  get lastElementChild() { return this.children.length ? this.children[this.children.length - 1] : null; }
  addEventListener(type, fn, opts) {
    const list = this._listeners.get(type) || [];
    const entry = { fn };
    list.push(entry);
    this._listeners.set(type, list);
    if (opts && opts.signal) {
      opts.signal.addEventListener("abort", () => {
        const arr = this._listeners.get(type) || [];
        const idx = arr.indexOf(entry);
        if (idx >= 0) arr.splice(idx, 1);
      });
    }
  }
  dispatchEvent(evt) {
    const list = [...(this._listeners.get(evt.type) || [])];
    for (const item of list) item.fn(evt);
    return true;
  }
  remove() {
    this.isConnected = false;
    if (this.parentNode) {
      const idx = this.parentNode.children.indexOf(this);
      if (idx >= 0) this.parentNode.children.splice(idx, 1);
      this.parentNode = null;
    }
  }
  querySelector(sel) {
    return this.querySelectorAll(sel)[0] || null;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const ch of node.children) {
        if (ch.matches(sel)) out.push(ch);
        walk(ch);
      }
    };
    walk(this);
    return out;
  }
  append(...nodes) {
    for (const n of nodes) {
      n.parentNode = this;
      this.children.push(n);
    }
  }
  getAttribute(k) { return this.attrs.has(k) ? this.attrs.get(k) : null; }
  hasAttribute(k) { return this.attrs.has(k); }
  setAttribute(k, v) { this.attrs.set(k, String(v)); if (k === "id") this.id = String(v); }
  removeAttribute(k) { this.attrs.delete(k); }
  contains(node) {
    let cur = node;
    while (cur) {
      if (cur === this) return true;
      cur = cur.parentNode;
    }
    return false;
  }
  matches(sel) {
    if (sel === ":focus-visible") return this.focusVisible;
    return sel.split(",").map((s) => s.trim()).some((part) => {
      if (part === "[data-tip]") return this.hasAttribute("data-tip");
      if (part === "[data-opt-tip]") return this.hasAttribute("data-opt-tip");
      if (part === "[title]") return this.hasAttribute("title");
      if (part === "[data-step-tip]") return this.hasAttribute("data-step-tip");
      if (part === ".chart-col") return this.classList.contains("chart-col");
      if (part === "#sb-step-tip-text") return this.id === "sb-step-tip-text";
      if (part.startsWith(".")) return this.classList.contains(part.slice(1));
      if (part === "button") return this.tagName === "BUTTON";
      if (part === "a[href]") return this.tagName === "A" && this.hasAttribute("href");
      if (part === "label") return this.tagName === "LABEL";
      if (part === "input") return this.tagName === "INPUT";
      if (part === "select") return this.tagName === "SELECT";
      if (part === "textarea") return this.tagName === "TEXTAREA";
      if (part === "summary") return this.tagName === "SUMMARY";
      if (part.startsWith("[role='")) {
        const val = part.slice(7, -2);
        return this.getAttribute("role") === val;
      }
      if (part.startsWith("[contenteditable]")) {
        return this.hasAttribute("contenteditable") && this.getAttribute("contenteditable") !== "false";
      }
      return false;
    });
  }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (typeof cur.matches === "function" && cur.matches(sel)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  getBoundingClientRect() { return this._rect; }
}

function makeEnv() {
  const docListeners = new Map();
  const winListeners = new Map();
  let nextTimerId = 1;
  const timers = new Map();
  const body = new MockElement("body");
  const doc = {
    body,
    documentElement: { clientWidth: 390, clientHeight: 844 },
    createElement: (tag) => {
      const el = new MockElement(tag, {}, { rect: { left: 0, top: 0, width: 160, height: 48, bottom: 48, right: 160 } });
      Object.defineProperty(el, "innerHTML", {
        set(html) {
          el.children = [];
          if (String(html).includes("sb-step-tip-text")) {
            const btn = new MockElement("button", { type: "button", class: "btn btn-subtle" });
            btn.append(new MockElement("span", {}));
            const txt = new MockElement("div", { id: "sb-step-tip-text" });
            el.append(btn, txt);
          }
        },
        get() { return ""; },
      });
      return el;
    },
    getElementById: (id) => body.children.find((c) => c.id === id) || null,
    addEventListener(type, fn, opts) {
      const list = docListeners.get(type) || [];
      const entry = { fn };
      list.push(entry);
      docListeners.set(type, list);
      if (opts && opts.signal) {
        opts.signal.addEventListener("abort", () => {
          const arr = docListeners.get(type) || [];
          const idx = arr.indexOf(entry);
          if (idx >= 0) arr.splice(idx, 1);
        });
      }
    },
    dispatchEvent(evt) {
      const list = [...(docListeners.get(evt.type) || [])];
      for (const item of list) item.fn(evt);
      return true;
    },
  };
  const win = {
    innerWidth: 390,
    innerHeight: 844,
    matchMedia: () => ({ matches: false }),
    setTimeout(fn, ms) {
      const id = nextTimerId++;
      timers.set(id, { fn, ms });
      return id;
    },
    clearTimeout(id) { timers.delete(id); },
    addEventListener(type, fn, opts) {
      const list = winListeners.get(type) || [];
      const entry = { fn };
      list.push(entry);
      winListeners.set(type, list);
      if (opts && opts.signal) {
        opts.signal.addEventListener("abort", () => {
          const arr = winListeners.get(type) || [];
          const idx = arr.indexOf(entry);
          if (idx >= 0) arr.splice(idx, 1);
        });
      }
    },
  };
  function makeEvt(type, props = {}) {
    return {
      type,
      defaultPrevented: false,
      propagationStopped: false,
      preventDefault() { this.defaultPrevented = true; },
      stopPropagation() { this.propagationStopped = true; },
      ...props,
    };
  }
  function flushTimers() {
    for (const [id, entry] of [...timers.entries()]) {
      timers.delete(id);
      entry.fn();
    }
  }
  return { doc, win, body, timers, docListeners, makeEvt, flushTimers };
}

// Scenario A: Touch tap on ? help button toggles open once, second tap closes, preserves existing aria-describedby.
{
  const { doc, win, body, makeEvt } = makeEnv();
  const ctrl = createFloatingTooltipController(doc, win);
  const helpBtn = new MockElement("button", {
    class: "fg-help-tip",
    "data-tip": "Help details",
    "aria-expanded": "false",
    "aria-describedby": "existing-hint",
  });
  body.append(helpBtn);

  // Touch browsers fire pointerover -> pointerdown -> click
  doc.dispatchEvent(makeEvt("pointerover", { target: helpBtn, pointerType: "touch" }));
  assert.equal(ctrl.getState().state, "idle", "touch pointerover must not open hover preview");
  doc.dispatchEvent(makeEvt("pointerdown", { target: helpBtn, pointerType: "touch" }));
  const click1 = makeEvt("click", { target: helpBtn });
  doc.dispatchEvent(click1);
  assert.equal(click1.defaultPrevented, true);
  assert.equal(click1.propagationStopped, true);
  assert.equal(ctrl.getState().state, "pinned");
  assert.equal(ctrl.getState().text, "Help details");
  assert.equal(helpBtn.getAttribute("aria-expanded"), "true");
  assert.equal(helpBtn.getAttribute("aria-describedby"), "existing-hint fg-floating-tip");
  assert.equal(helpBtn.classList.contains("is-tip-open"), true);

  // Touch pointerout must not close pinned tooltip
  doc.dispatchEvent(makeEvt("pointerout", { target: helpBtn, relatedTarget: body, pointerType: "touch" }));
  assert.equal(ctrl.getState().state, "pinned");

  // Second tap on same help button toggles closed (pointerdown must NOT pre-hide it!)
  doc.dispatchEvent(makeEvt("pointerdown", { target: helpBtn, pointerType: "touch" }));
  assert.equal(ctrl.getState().state, "pinned");
  doc.dispatchEvent(makeEvt("click", { target: helpBtn }));
  assert.equal(ctrl.getState().state, "idle");
  assert.equal(helpBtn.getAttribute("aria-expanded"), "false");
  assert.equal(helpBtn.getAttribute("aria-describedby"), "existing-hint", "must preserve pre-existing aria-describedby token");
  assert.equal(helpBtn.classList.contains("is-tip-open"), false);
  ctrl.dispose();
}

// Scenario B: Desktop hover -> click -> click (preview -> pinned -> idle), and pinned resists incidental hover.
{
  const { doc, win, body, makeEvt, flushTimers } = makeEnv();
  const ctrl = createFloatingTooltipController(doc, win);
  const helpA = new MockElement("button", { "data-tip": "Tip A", "aria-expanded": "false" });
  const helpB = new MockElement("button", { "data-tip": "Tip B", "aria-expanded": "false" });
  body.append(helpA, helpB);

  doc.dispatchEvent(makeEvt("pointerover", { target: helpA, pointerType: "mouse" }));
  assert.equal(ctrl.getState().state, "preview");

  // Clicking hovered helpA promotes preview -> pinned (does not close!)
  doc.dispatchEvent(makeEvt("pointerdown", { target: helpA, pointerType: "mouse" }));
  doc.dispatchEvent(makeEvt("click", { target: helpA }));
  assert.equal(ctrl.getState().state, "pinned");

  // Hovering helpB while helpA is pinned must NOT clobber helpA
  doc.dispatchEvent(makeEvt("pointerover", { target: helpB, pointerType: "mouse" }));
  assert.equal(ctrl.getState().state, "pinned");
  assert.equal(ctrl.getState().anchor, helpA);
  assert.equal(helpA.getAttribute("aria-describedby"), "fg-floating-tip");

  // Clicking helpB switches directly to pinned helpB and cleanly removes aria-describedby from helpA (even after preview -> pinned!)
  doc.dispatchEvent(makeEvt("pointerdown", { target: helpB, pointerType: "mouse" }));
  doc.dispatchEvent(makeEvt("click", { target: helpB }));
  assert.equal(ctrl.getState().state, "pinned");
  assert.equal(ctrl.getState().anchor, helpB);
  assert.equal(helpA.getAttribute("aria-expanded"), "false");
  assert.equal(helpA.getAttribute("aria-describedby"), null, "preview -> pinned -> switch must fully remove controller aria-describedby from previous anchor");
  assert.equal(helpB.getAttribute("aria-expanded"), "true");
  assert.equal(helpB.getAttribute("aria-describedby"), "fg-floating-tip");

  // Outside pointerdown dismisses pinned tooltip and removes aria-describedby
  doc.dispatchEvent(makeEvt("pointerdown", { target: body, pointerType: "mouse" }));
  assert.equal(ctrl.getState().state, "idle");
  assert.equal(helpB.getAttribute("aria-describedby"), null);

  // Pending 90ms hover whose anchor detaches before timer fires must reset to idle and NOT consume Escape
  const optC = new MockElement("button", { "data-opt-tip": "Delayed C" });
  body.append(optC);
  doc.dispatchEvent(makeEvt("pointerover", { target: optC, pointerType: "mouse" }));
  assert.equal(ctrl.getState().state, "pending");
  optC.isConnected = false;
  flushTimers();
  assert.equal(ctrl.getState().state, "idle", "detached pending anchor must return to idle on timer expiry");
  const escAfterDetach = makeEvt("keydown", { key: "Escape" });
  doc.dispatchEvent(escAfterDetach);
  assert.equal(escAfterDetach.propagationStopped, false, "Escape must not be consumed after pending anchor detached");

  // Pending 90ms hover whose anchor detaches via MutationObserver/reconcile BEFORE timer fires must immediately reset & cancel timer
  const optD = new MockElement("button", { "data-opt-tip": "Delayed D" });
  body.append(optD);
  doc.dispatchEvent(makeEvt("pointerover", { target: optD, pointerType: "mouse" }));
  assert.equal(ctrl.getState().state, "pending");
  optD.isConnected = false;
  ctrl.reconcile();
  assert.equal(ctrl.getState().state, "idle", "reconcile during pending must immediately reset to idle");
  const escAfterReconcile = makeEvt("keydown", { key: "Escape" });
  doc.dispatchEvent(escAfterReconcile);
  assert.equal(escAfterReconcile.propagationStopped, false, "Escape must not be consumed after pending reconcile");
  flushTimers();
  assert.equal(ctrl.getState().state, "idle");
  ctrl.dispose();
}

// Scenario C: Category B action button (with nested SVG) - desktop hover works without flicker, touch tap never pins or prevents click.
{
  const { doc, win, body, timers, makeEvt, flushTimers } = makeEnv();
  const ctrl = createFloatingTooltipController(doc, win);
  const actionBtn = new MockElement("button", { "data-opt-tip": "Strict mode desc" });
  const svgIcon = new MockElement("svg", {});
  const svgPath = new MockElement("path", {});
  svgIcon.append(svgPath);
  actionBtn.append(svgIcon);
  body.append(actionBtn);

  // Touch tap on action button: no tooltip, click not prevented
  doc.dispatchEvent(makeEvt("pointerover", { target: svgPath, pointerType: "touch" }));
  doc.dispatchEvent(makeEvt("pointerdown", { target: svgPath, pointerType: "touch" }));
  const touchClick = makeEvt("click", { target: svgPath });
  doc.dispatchEvent(touchClick);
  assert.equal(ctrl.getState().state, "idle");
  assert.equal(touchClick.defaultPrevented, false);
  assert.equal(touchClick.propagationStopped, false);

  // Desktop hover over SVG child schedules 90ms timer; moving to sibling inside same button does not restart timer
  doc.dispatchEvent(makeEvt("pointerover", { target: svgPath, pointerType: "mouse" }));
  assert.equal(ctrl.getState().state, "pending");
  assert.equal(timers.size, 1);
  const firstTimerId = [...timers.keys()][0];
  doc.dispatchEvent(makeEvt("pointerout", { target: svgPath, relatedTarget: svgIcon, pointerType: "mouse" }));
  doc.dispatchEvent(makeEvt("pointerover", { target: svgIcon, pointerType: "mouse" }));
  assert.equal([...timers.keys()][0], firstTimerId, "moving inside same anchor must not restart pending timer");

  // Escape during pending cancels timer -> flushTimers must NOT reopen
  const esc = makeEvt("keydown", { key: "Escape" });
  doc.dispatchEvent(esc);
  assert.equal(esc.propagationStopped, true);
  assert.equal(ctrl.getState().state, "idle");
  flushTimers();
  assert.equal(ctrl.getState().state, "idle");
  ctrl.dispose();
}

// Scenario D: Touch-only native [title] fallback works for passive badges, skips elements inside buttons.
{
  const { doc, win, body, makeEvt } = makeEnv();
  const ctrl = createFloatingTooltipController(doc, win);
  const badge = new MockElement("span", { title: "Rank #1 next account" });
  const drawerBtn = new MockElement("button", {});
  const chipInsideBtn = new MockElement("span", { title: "Inside button" });
  drawerBtn.append(chipInsideBtn);
  body.append(badge, drawerBtn);

  // Mouse click on passive title badge does NOT hijack native title
  doc.dispatchEvent(makeEvt("pointerdown", { target: badge, pointerType: "mouse" }));
  doc.dispatchEvent(makeEvt("click", { target: badge }));
  assert.equal(ctrl.getState().state, "idle");

  // Touch tap on passive title badge opens floating tooltip
  doc.dispatchEvent(makeEvt("pointerdown", { target: badge, pointerType: "touch" }));
  doc.dispatchEvent(makeEvt("click", { target: badge }));
  assert.equal(ctrl.getState().state, "pinned");
  assert.equal(ctrl.getState().text, "Rank #1 next account");

  // Touch tap on chip INSIDE a button dismisses old tooltip and never hijacks the button
  doc.dispatchEvent(makeEvt("pointerdown", { target: chipInsideBtn, pointerType: "touch" }));
  const btnClick = makeEvt("click", { target: chipInsideBtn });
  doc.dispatchEvent(btnClick);
  assert.equal(ctrl.getState().state, "idle");
  assert.equal(btnClick.defaultPrevented, false);
  ctrl.dispose();
}

// Scenario E: Scroll inside pinned tooltip keeps open; scroll outside dismisses; detached anchor reconciles; overlay mutual exclusion & dispose cleanup.
{
  const { doc, win, body, timers, docListeners, makeEvt, flushTimers } = makeEnv();
  const ctrl = createFloatingTooltipController(doc, win);
  const helpBtn = new MockElement("button", { "data-tip": "Scrollable tip", "aria-expanded": "false" });
  body.append(helpBtn);

  doc.dispatchEvent(makeEvt("pointerdown", { target: helpBtn, pointerType: "touch" }));
  doc.dispatchEvent(makeEvt("click", { target: helpBtn }));
  assert.equal(ctrl.getState().state, "pinned");
  const tipEl = doc.getElementById("fg-floating-tip");
  assert.ok(tipEl);
  assert.equal(tipEl.classList.contains("is-pinned"), true);

  // Scroll inside tipEl keeps open
  doc.dispatchEvent(makeEvt("scroll", { target: tipEl }));
  assert.equal(ctrl.getState().state, "pinned");

  // Scroll outside tipEl dismisses
  doc.dispatchEvent(makeEvt("scroll", { target: body }));
  assert.equal(ctrl.getState().state, "idle");

  // Reopen, then detach anchor -> reconcile() cleans up
  doc.dispatchEvent(makeEvt("click", { target: helpBtn }));
  assert.equal(ctrl.getState().state, "pinned");
  helpBtn.isConnected = false;
  ctrl.reconcile();
  assert.equal(ctrl.getState().state, "idle");

  // Mutual exclusion with other overlays (e.g. step-tip or chart-tip)
  helpBtn.isConnected = true;
  doc.dispatchEvent(makeEvt("click", { target: helpBtn }));
  assert.equal(ctrl.getState().state, "pinned");
  notifyFloatingOverlayOpen("step-tip", doc);
  assert.equal(ctrl.getState().state, "idle");

  // Dispose cancels pending timers and removes all document listeners
  const optBtn = new MockElement("button", { "data-opt-tip": "Delayed" });
  body.append(optBtn);
  doc.dispatchEvent(makeEvt("pointerover", { target: optBtn, pointerType: "mouse" }));
  assert.equal(ctrl.getState().state, "pending");
  ctrl.dispose();
  flushTimers();
  assert.equal(ctrl.getState().state, "idle");
  assert.equal((docListeners.get("click") || []).length, 0, "dispose must abort all document listeners");
}

// Scenario F: createChartTooltipController - desktop hover, pin, cross-column exclusion, Escape while hovered, touch tap toggle, and mutual exclusion with floating tips.
{
  const { doc, win, body, makeEvt } = makeEnv();
  const rootListeners = new Map();
  const rootEl = new MockElement("div", { id: "app" });
  rootEl.addEventListener = (type, fn, opts) => {
    const list = rootListeners.get(type) || [];
    const entry = { fn };
    list.push(entry);
    rootListeners.set(type, list);
    if (opts && opts.signal) {
      opts.signal.addEventListener("abort", () => {
        const arr = rootListeners.get(type) || [];
        const idx = arr.indexOf(entry);
        if (idx >= 0) arr.splice(idx, 1);
      });
    }
  };
  rootEl.dispatchEvent = (evt) => {
    const list = [...(rootListeners.get(evt.type) || [])];
    for (const item of list) item.fn(evt);
    return true;
  };
  const colA = new MockElement("div", { class: "chart-col", "aria-expanded": "false" });
  const colB = new MockElement("div", { class: "chart-col", "aria-expanded": "false" });
  const helpBtn = new MockElement("button", { "data-tip": "Chart help", "aria-expanded": "false" });
  rootEl.append(colA, colB, helpBtn);
  body.append(rootEl);

  const floatCtrl = createFloatingTooltipController(doc, win);
  const chartCtrl = createChartTooltipController(rootEl, doc);

  // Desktop hover colA -> opens preview (not pinned)
  rootEl.dispatchEvent(makeEvt("pointerover", { target: colA, pointerType: "mouse" }));
  assert.equal(chartCtrl.getState().activeCol, colA);
  assert.equal(chartCtrl.getState().pinned, false);
  assert.equal(colA.classList.contains("is-tip-open"), true);

  // Click colA -> promotes to pinned
  doc.dispatchEvent(makeEvt("pointerdown", { target: colA, pointerType: "mouse" }));
  rootEl.dispatchEvent(makeEvt("click", { target: colA }));
  assert.equal(chartCtrl.getState().activeCol, colA);
  assert.equal(chartCtrl.getState().pinned, true);

  // Hovering colB while colA is pinned must NOT open colB (zero double tooltips)
  rootEl.dispatchEvent(makeEvt("pointerover", { target: colB, pointerType: "mouse" }));
  assert.equal(chartCtrl.getState().activeCol, colA);
  assert.equal(colB.classList.contains("is-tip-open"), false);

  // Escape closes pinned colA even while mouse remains hovered on colA
  const escChart = makeEvt("keydown", { key: "Escape" });
  doc.dispatchEvent(escChart);
  assert.equal(escChart.propagationStopped, true);
  assert.equal(chartCtrl.getState().activeCol, null);
  assert.equal(colA.classList.contains("is-tip-open"), false);

  // Touch tap on colB toggles open and second tap toggles closed
  rootEl.dispatchEvent(makeEvt("pointerover", { target: colB, pointerType: "touch" }));
  assert.equal(chartCtrl.getState().activeCol, null);
  doc.dispatchEvent(makeEvt("pointerdown", { target: colB, pointerType: "touch" }));
  rootEl.dispatchEvent(makeEvt("click", { target: colB }));
  assert.equal(chartCtrl.getState().activeCol, colB);
  assert.equal(chartCtrl.getState().pinned, true);
  assert.equal(colB.classList.contains("is-tip-open"), true);
  doc.dispatchEvent(makeEvt("pointerdown", { target: colB, pointerType: "touch" }));
  rootEl.dispatchEvent(makeEvt("click", { target: colB }));
  assert.equal(chartCtrl.getState().activeCol, null);
  assert.equal(chartCtrl.getState().pinned, false);
  assert.equal(colB.classList.contains("is-tip-open"), false);

  // Reopen colB via touch tap, then opening floating help tip closes active chart tooltip via mutual exclusion
  doc.dispatchEvent(makeEvt("pointerdown", { target: colB, pointerType: "touch" }));
  rootEl.dispatchEvent(makeEvt("click", { target: colB }));
  assert.equal(chartCtrl.getState().activeCol, colB);
  doc.dispatchEvent(makeEvt("pointerdown", { target: helpBtn, pointerType: "touch" }));
  doc.dispatchEvent(makeEvt("click", { target: helpBtn }));
  assert.equal(floatCtrl.getState().state, "pinned");
  assert.equal(chartCtrl.getState().activeCol, null);

  // Reopening chart tooltip via mouse hover closes floating tooltip
  rootEl.dispatchEvent(makeEvt("pointerover", { target: colA, pointerType: "mouse" }));
  assert.equal(chartCtrl.getState().activeCol, colA);
  assert.equal(floatCtrl.getState().state, "idle");

  // Reconcile cleans up detached chart column
  colA.isConnected = false;
  chartCtrl.reconcile();
  assert.equal(chartCtrl.getState().activeCol, null);

  chartCtrl.dispose();
  floatCtrl.dispose();
}

// Scenario G: createStepTipController behavioral tests (touch tap toggle, copy button preservation, .md-file-pill touch safety, clamped .sb-prompt-text overflow, data-step-key refresh restoration, mutual exclusion, Escape).
{
  const { doc, win, body, makeEvt, flushTimers } = makeEnv();
  const rootEl = new MockElement("div", { id: "app" });
  body.append(rootEl);
  const copied = [];
  const floatCtrl = createFloatingTooltipController(doc, win);
  const stepCtrl = createStepTipController({
    root: rootEl,
    doc,
    win,
    copyIconHtml: "",
    getCopyLabel: () => "Copy",
    onCopy: (text) => { copied.push(text); },
  });

  // 1. Clamped .sb-prompt-text overflow detected even when outer .sb-prompt-quote has identical label & detail
  const promptQuote = new MockElement("div", { id: "sb-prompt", class: "sb-prompt-quote" });
  const promptText = new MockElement("div", { class: "sb-prompt-text" }, { scrollHeight: 80, clientHeight: 40 });
  promptQuote.textContent = "Long truncated prompt";
  promptQuote.append(promptText);
  const filePill = new MockElement("button", { class: "md-file-pill", "data-step-tip": "full/path/file.ts" });
  filePill.textContent = "file.ts";
  const footGrid = new MockElement("div", { class: "foot-grid", "data-step-key": "foot-grid:call-1", "data-step-tip": "Total 12,345 tokens" });
  footGrid.textContent = "12.3K";
  const helpBtn = new MockElement("button", { "data-tip": "Help tip", "aria-expanded": "false" });
  rootEl.append(promptQuote, filePill, footGrid, helpBtn);

  // Touch tap on .md-file-pill must NOT open step-tip (nor focusin without :focus-visible)
  rootEl.dispatchEvent(makeEvt("pointerover", { target: filePill, pointerType: "touch" }));
  rootEl.dispatchEvent(makeEvt("focusin", { target: filePill }));
  rootEl.dispatchEvent(makeEvt("click", { target: filePill }));
  flushTimers();
  assert.equal(stepCtrl.getState().open, false, "touch tap on .md-file-pill must never open step-tip");

  // Touch tap on clamped .sb-prompt-quote opens pinned step-tip immediately
  doc.dispatchEvent(makeEvt("pointerdown", { target: promptText, pointerType: "touch" }));
  rootEl.dispatchEvent(makeEvt("click", { target: promptText }));
  assert.equal(stepCtrl.getState().open, true, "clamped .sb-prompt-text must qualify and open on touch tap");
  assert.equal(stepCtrl.getState().pinned, true);
  assert.equal(stepCtrl.getState().text, "Long truncated prompt");

  // Tapping Copy button inside #sb-step-tip copies text and keeps popover open
  const tipDom = doc.getElementById("sb-step-tip");
  const copyBtn = tipDom.querySelector("button");
  doc.dispatchEvent(makeEvt("pointerdown", { target: copyBtn, pointerType: "touch" }));
  assert.equal(stepCtrl.getState().open, true, "pointerdown on copy button inside popover must not dismiss it");
  copyBtn.dispatchEvent(makeEvt("click", { target: copyBtn }));
  assert.deepEqual(copied, ["Long truncated prompt"]);

  // Second tap on same anchor closes pinned step-tip
  doc.dispatchEvent(makeEvt("pointerdown", { target: promptText, pointerType: "touch" }));
  rootEl.dispatchEvent(makeEvt("click", { target: promptText }));
  assert.equal(stepCtrl.getState().open, false);

  // Open on foot-grid, replace DOM during telemetry refresh -> refresh() restores anchor via data-step-key and updates text
  rootEl.dispatchEvent(makeEvt("click", { target: footGrid }));
  assert.equal(stepCtrl.getState().open, true);
  assert.equal(stepCtrl.getState().text, "Total 12,345 tokens");
  footGrid.remove();
  const footGrid2 = new MockElement("div", { class: "foot-grid", "data-step-key": "foot-grid:call-1", "data-step-tip": "Total 15,000 tokens" });
  footGrid2.textContent = "15.0K";
  rootEl.append(footGrid2);
  stepCtrl.refresh();
  assert.equal(stepCtrl.getState().open, true);
  assert.equal(stepCtrl.getState().anchor, footGrid2, "refresh() must rebind detached footer anchor by data-step-key");
  assert.equal(stepCtrl.getState().text, "Total 15,000 tokens");

  // Opening floating help tip via hover (no pointerdown) closes step-tip purely via fg-overlay-open mutual exclusion
  doc.dispatchEvent(makeEvt("pointerover", { target: helpBtn, pointerType: "mouse" }));
  assert.equal(floatCtrl.getState().state, "preview");
  assert.equal(stepCtrl.getState().open, false, "floating help tip hover must close step-tip via fg-overlay-open");

  // Pending hover on footGrid2 replaced by footGrid3 before 180ms timer fires -> refresh() rebinds and timer opens cleanly on footGrid3
  rootEl.dispatchEvent(makeEvt("pointerover", { target: footGrid2, pointerType: "mouse" }));
  footGrid2.remove();
  const footGrid3 = new MockElement("div", { class: "foot-grid", "data-step-key": "foot-grid:call-1", "data-step-tip": "Total 18,000 tokens" });
  footGrid3.textContent = "18.0K";
  rootEl.append(footGrid3);
  stepCtrl.refresh();
  flushTimers();
  assert.equal(stepCtrl.getState().open, true, "rebound pending step-tip anchor must open cleanly when timer fires");
  assert.equal(stepCtrl.getState().anchor, footGrid3);
  assert.equal(stepCtrl.getState().text, "Total 18,000 tokens");

  // Escape closes step-tip and consumes event
  const escStep = makeEvt("keydown", { key: "Escape" });
  doc.dispatchEvent(escStep);
  assert.equal(escStep.propagationStopped, true);
  assert.equal(stepCtrl.getState().open, false);

  stepCtrl.dispose();
  floatCtrl.dispose();
}

console.log(JSON.stringify({ ok: true }));
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", driver],
            cwd=str(REPO_ROOT),
            env={
                **dict(__import__("os").environ),
                "UI_DIR": str(UI_DIR),
                "SHARED_SRC": str(shared_src),
                "ORCH_SRC": str(orch_src),
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")

        # Verify thin caller delegation to unified popover-ui controllers (no duplicated inline state machines or helpTip copies).
        sidebar_src = (UI_DIR / "src" / "sidebar.ts").read_text(encoding="utf-8")
        self.assertIn("createStepTipController(", sidebar_src)
        self.assertIn("disposeFloatingTooltips()", sidebar_src)
        self.assertIn('data-step-key="foot-grid:', sidebar_src)
        self.assertIn('data-step-key="foot-ctx:', sidebar_src)

        dashboard_src = (UI_DIR / "src" / "dashboard.ts").read_text(encoding="utf-8")
        self.assertIn("@media (hover: hover)", dashboard_src)
        self.assertNotIn(".chart-col:hover .chart-tooltip", dashboard_src)
        self.assertIn("createChartTooltipController(root, document)", dashboard_src)
        self.assertIn("chartTooltipCtrl.reconcile()", dashboard_src)
        self.assertIn("installFloatingTooltips();", dashboard_src)

        agents_src = (UI_DIR / "src" / "agents-ui.ts").read_text(encoding="utf-8")
        self.assertIn('renderHelpTip(t("agentsHubSub"))', agents_src)
        self.assertNotIn("function helpTip(", agents_src)
        self.assertIn("@media (hover: none), (pointer: coarse)", agents_src)


if __name__ == "__main__":
    unittest.main()
