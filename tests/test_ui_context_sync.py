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
  captureConfigSyncSnapshot,
  needsConfigSyncNotice,
  updatePendingConfigSync,
  decideModelContextAction,
} = mod;

const baseInput = {
  hostBoundSessionKey: "0933734b-32bf-4b26-93a6-5c3ecc2582db",
  prefs: {
    session_key: "0933734b-32bf-4b26-93a6-5c3ecc2582db",
    has_session_override: false,
    codex_enabled: false,
    delegation_strategy: "balanced",
    orchestration_note: "",
  },
  pendingConfigSync: null,
  shouldAutoAttachUnboundSync: false,
  autoSyncContextAttached: false,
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

// 6. Changing strategy or orchestration_note while Codex ON -> pending_config; reverting clears it.
const stratChangedPrefs = { ...nextEnabledPrefs, delegation_strategy: "codex_first" };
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

// 9. Unbound Follow-Conversation -> unbound_sync pill; once permanent key arrives, clears even before prefs catch up.
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: null,
    shouldAutoAttachUnboundSync: true,
  }),
  { kind: "attach", reason: "unbound_sync", key: "" },
);
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: "0933734b-32bf-4b26-93a6-5c3ecc2582db",
    prefs: { ...baseInput.prefs, session_key: null },
    autoSyncContextAttached: true,
  }),
  { kind: "empty" },
);
assert.deepEqual(
  decideModelContextAction({
    ...baseInput,
    hostBoundSessionKey: "0933734b-32bf-4b26-93a6-5c3ecc2582db",
    prefs: { ...baseInput.prefs, session_key: "other-session-id" },
    autoSyncContextAttached: false,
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
    shouldAutoAttachUnboundSync: false,
    hasAgyAlert: true,
  }),
  { kind: "attach", reason: "quota_alert", key: "" },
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

console.log(JSON.stringify({ ok: true, cases: 12 }));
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
        self.assertEqual(payload.get("cases"), 12)


if __name__ == "__main__":
    unittest.main()
