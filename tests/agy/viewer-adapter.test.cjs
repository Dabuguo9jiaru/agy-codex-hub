'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const { createViewerAdapter } = require('../../codex_mcp/agy/viewer-adapter.cjs');

const scratch = fs.mkdtempSync(path.join(__dirname, 'scratch-adapter-'));
test.after(() => fs.rmSync(scratch, { recursive: true, force: true }));

const primary = { accountId: 'active', email: 'first+tag@example.test', hasRefreshToken: false };
const backup = { accountId: 'backup', email: 'second+tag@example.test', hasRefreshToken: true };
const third = { accountId: 'third', email: 'third@example.test', hasRefreshToken: true };
const secret = 'token-fixture-do-not-disclose';
const privatePath = 'C:/private/account-credentials.json';

function harness(options = {}) {
  const state = {
    active: { email: primary.email, sources: { hostEmail: primary.email } },
    overview: { activeAccountEmail: primary.email, accounts: [primary, backup, third] },
    now: 1_000,
    directQuery: false,
    events: [],
    restartIssues: [],
    workerAlive: true,
    desktopExecutable: privatePath,
    refresh: async () => ({ ok: true, status: 'unchanged' }),
    switch: async (email, { restartClient }) => {
      const staged = await restartClient();
      return { ok: staged.ok, restartPending: staged.ok, rolledBack: !staged.ok };
    }
  };
  const adapter = createViewerAdapter({
    viewerModules: {
      accounts: {
        getSharedAccountsManager(opts) {
          state.events.push('manager');
          state.managerOptions = opts;
          return {
            detectCurrentActiveAccount() {
              state.events.push('detect');
              return state.active;
            },
            getOverviewState() {
              state.events.push('read');
              return state.overview;
            },
            refreshAccountQuota: (...args) => state.refresh(...args),
            switchActiveAccount: (...args) => state.switch(...args)
          };
        }
      },
      collector: {
        getPluginSettings(opts) {
          state.settingsOptions = opts;
          return { directBackupAccountQuotaQueryEnabled: state.directQuery, proxyPassword: secret };
        },
        fetchQuotaSnapshotFromHost(args) {
          state.snapshotArgs = args;
          return { ok: true, snapshot: { pools: [] } };
        }
      },
      launcher: {
        resolveDesktopExecutable() {
          state.events.push('resolve-executable');
          return state.desktopExecutable;
        },
        relaunchDesktopHost() { assert.fail('Test must never restart the host'); }
      }
    },
    existsSync: (file) => file === privatePath,
    dataDir: fs.mkdtempSync(path.join(scratch, 'data-')),
    stateDir: 'test-state',
    nowFn: () => state.now,
    onRestartIssue: (message) => state.restartIssues.push(message),
    stageRestartWorker: async () => {
      state.events.push('ready');
      return {
        isAlive: () => state.workerAlive,
        sendGo: (_onWriteError, onWritten) => {
          state.events.push('go');
          onWritten?.();
          return true;
        },
        abort: () => state.events.push('abort')
      };
    },
    ...options
  });
  return { state, adapter };
}

function assertRedacted(value) {
  const encoded = JSON.stringify(value);
  for (const hidden of [secret, privatePath, 'stack trace', 'credential', 'proxyPassword', 'diagnostic']) {
    assert.ok(!encoded.includes(hidden), `output contained ${hidden}`);
  }
}

test('projects the actual Viewer account, quota buckets, settings and restart state', async () => {
  const { state, adapter } = harness();
  state.directQuery = true;
  state.overview.accounts = [primary, {
    ...backup, name: 'Backup', tierName: 'Pro', lastQuotaUpdatedAtMs: 950,
    accessToken: secret, credential: { refreshToken: secret }, diagnostic: privatePath,
    quotaSnapshot: { pools: [
      { poolKey: 'shared_3p_pool', primaryBucket: { windowShort: '5h', remainingFraction: 0, resetAtMs: 1000 } },
      { poolKey: 'shared_gemini_argon' },
      { poolKey: 'shared_gemini_main', buckets: [
        { windowKey: '5h', remainingFraction: 0.65, resetAtMs: 2000, proxyPassword: secret },
        { windowKey: 'weekly', remainingFraction: 0.25, resetTimeIso: new Date(500).toISOString() }
      ] }
    ] }
  }];
  state.overview.diagnosticsPath = privatePath;
  state.overview.lastDiagnostics = [{ stack: 'stack trace' }];
  state.overview.autoSwitchStatus = { lastResult: {
    ok: false, toEmail: backup.email, rolledBack: true, reason: privatePath, error: secret
  } };

  const result = await adapter.getOverview();
  assert.deepEqual(state.events, ['manager', 'detect', 'read']);
  assert.equal(result.schemaVersion, 1);
  assert.equal(result.viewerAvailable, true);
  assert.equal(result.viewerError, null);
  assert.equal(result.directBackupQueryEnabled, true);
  assert.deepEqual(state.settingsOptions, { stateDir: 'test-state' });
  assert.equal(state.managerOptions.stateDir, 'test-state');
  assert.deepEqual(result.active, { email: primary.email, source: 'host_live' });
  assert.deepEqual(result.accounts, [{
    accountId: 'active', email: primary.email, name: null, tierLabel: null, isActive: true,
    switchable: false, switchBlockReason: 'already_active', quotaUpdatedAtMs: null, pools: []
  }, {
    accountId: 'backup', email: backup.email, name: 'Backup', tierLabel: 'Pro',
    isActive: false, switchable: true, switchBlockReason: null, quotaUpdatedAtMs: 950,
    pools: [{
      poolKey: 'shared_gemini_main', label: 'Gemini',
      fiveHour: { remainingPct: 65, resetAtMs: 2000, isResetPassed: false },
      weekly: { remainingPct: 25, resetAtMs: 500, isResetPassed: true }
    }, {
      poolKey: 'shared_3p_pool', label: 'Claude / GPT',
      fiveHour: { remainingPct: 0, resetAtMs: 1000, isResetPassed: true },
      weekly: null
    }]
  }]);
  assert.deepEqual(result.switchState, {
    status: 'failed', targetEmail: backup.email, rollback: 'reported_restored', messageCode: 'switch_failed'
  });
  assertRedacted(result);

  state.overview.autoSwitchStatus.lastResult = { ok: false, restartPending: true, toEmail: backup.email };
  assert.equal((await adapter.getOverview()).switchState.status, 'restart_pending');
  state.overview.autoSwitchStatus.lastResult = { ok: true, verifiedEffective: true, toEmail: backup.email };
  assert.equal((await adapter.getOverview()).switchState.status, 'verified');
  assert.equal(state.events.filter((event) => event === 'manager').length, 1);
});

test('maps active account evidence to the six contract sources', async () => {
  const { state, adapter } = harness();
  const mappings = [
    [{ hostEmail: primary.email, osEmail: primary.email }, 'host_live'],
    [{ hostEmail: backup.email, osEmail: primary.email }, 'os_credential'],
    [{ dbEmail: primary.email }, 'desktop_db'],
    [{ cliEmail: primary.email }, 'cli'],
    [{}, 'store_cached']
  ];
  for (const [sources, expected] of mappings) {
    state.active = { email: primary.email, sources };
    assert.equal((await adapter.getOverview()).active.source, expected);
  }
  state.active = { source: privatePath };
  assert.deepEqual((await adapter.getOverview()).active, { email: primary.email, source: 'store_cached' });
  state.overview.activeAccountEmail = null;
  assert.deepEqual((await adapter.getOverview()).active, { email: null, source: 'none' });
});

test('projects offload readiness from fresh Gemini and secondary pools regardless of auto-switch', async () => {
  const { state, adapter } = harness();
  test.after(() => adapter.close());
  const window = (windowKey, remainingPct, resetAtMs = state.now + 1000) =>
    ({ windowKey, remainingPct, resetAtMs, credential: secret });
  const gemini = (fiveHour, weekly, fiveHourReset) => ({
    poolKey: 'shared_gemini_main', buckets: [window('5h', fiveHour, fiveHourReset), window('weekly', weekly)]
  });
  const secondary = (fiveHour, weekly, fiveHourReset) => ({
    poolKey: 'shared_3p_pool', buckets: [window('5h', fiveHour, fiveHourReset), window('weekly', weekly)]
  });
  const account = (record, pools, lastQuotaUpdatedAtMs = state.now) => ({
    ...record, lastQuotaUpdatedAtMs, quotaSnapshot: { pools }
  });
  const query = async (pools, standby = [], capturedAt = state.now) => {
    state.overview.accounts = [account(primary, pools, capturedAt), ...standby];
    const result = await adapter.getOverview();
    assertRedacted(result.offloadAdvice);
    return result.offloadAdvice;
  };

  assert.deepEqual(await query([gemini(16, 60), secondary(10, 99)]), {
    status: 'healthy', geminiFiveHourPct: 16, geminiWeeklyPct: 60,
    hasEligibleStandby: false, secondaryPoolUsable: true, recommendedStrategy: null
  });
  assert.deepEqual(await query([gemini(15, 75), secondary(0, 20, state.now - 1)]), {
    status: 'low_no_standby', geminiFiveHourPct: 15, geminiWeeklyPct: 75,
    hasEligibleStandby: false, secondaryPoolUsable: true, recommendedStrategy: 'codex_first'
  });
  for (const pool of [gemini(80, 0), gemini(0, 80)]) {
    const advice = await query([pool, secondary(0, 20)]);
    assert.equal(advice.status, 'exhausted_no_standby');
    assert.equal(advice.secondaryPoolUsable, false);
    assert.equal(advice.recommendedStrategy, 'codex_first');
  }
  assert.equal((await query([gemini(0, 80, state.now - 1)])).status, 'healthy');
  const usableStandby = account(backup, [gemini(40, 25)]);
  for (const pool of [gemini(70, 15), gemini(0, 60)]) {
    const advice = await query([pool], [usableStandby]);
    assert.equal(advice.status, 'standby_available');
    assert.equal(advice.hasEligibleStandby, true);
    assert.equal(advice.recommendedStrategy, null);
  }
  state.now = 400_000;
  assert.equal((await query([gemini(12, 65)], [usableStandby])).status, 'low_no_standby');
  assert.equal((await query([gemini(12, 65)], [], 1_000)).status, 'unknown');
  assert.equal((await query([gemini(null, 65)])).status, 'healthy');
  assert.equal((await query([gemini(null, null)])).status, 'unknown');
  assert.equal((await query([gemini(0, null, state.now)])).status, 'unknown');
  assert.equal((await query([gemini(0, null)])).status, 'exhausted_no_standby');
  assert.equal((await query([gemini(null, 0)])).status, 'exhausted_no_standby');
  assert.equal((await query([gemini(15, null)])).status, 'low_no_standby');
  assert.equal((await query([gemini(null, 15)])).status, 'low_no_standby');
  const standby = account(backup, [gemini(40, 25)]);
  assert.equal((await query([gemini(null, 0)], [standby])).status, 'standby_available');
  assert.equal((await query([gemini(15, null)], [standby])).status, 'standby_available');
  assert.equal((await query([])).recommendedStrategy, null);
});

test('an invalid viewer configuration yields sanitized errors', async () => {
  const adapter = createViewerAdapter({ viewerDir: '', dataDir: scratch });
  const result = await adapter.getOverview();
  assert.equal(result.viewerAvailable, false);
  assert.equal(result.viewerError, 'viewer_invalid');
  assert.equal((await adapter.refreshQuota({ accountId: 'backup' })).reason, 'viewer_unavailable');
  assert.equal((await adapter.switchAccount({ accountId: 'backup' })).reason, 'viewer_unavailable');
});

test('refreshes active quota through the host snapshot and returns the sanitized updated account', async () => {
  const { state, adapter } = harness();
  state.refresh = async (email, { manual, fetchActiveHostSnapshot }) => {
    assert.equal(email, primary.email);
    assert.equal(manual, true);
    assert.equal((await fetchActiveHostSnapshot({ force: true, manual, accountScopeKey: 'active' })).ok, true);
    return { ok: true, status: 'updated', account: {
      ...primary, lastQuotaUpdatedAtMs: 980, accessToken: secret, lastQuotaError: privatePath
    } };
  };
  const result = await adapter.refreshQuota({ accountId: 'active' });
  assert.deepEqual(state.snapshotArgs, {
    manual: true, force: true, source: 'manual_account_refresh', expectedAccountScopeKey: 'active',
    allowDaemonFallback: true, allowHostOriginFallback: true, stateDir: 'test-state'
  });
  assert.equal(result.status, 'updated');
  assert.equal(result.account.quotaUpdatedAtMs, 980);
  assert.equal(result.account.isActive, true);
  assertRedacted(result);
});

test('maps refresh policy, rate limits, unchanged, skipped and unsuccessful outcomes', async () => {
  const { state, adapter } = harness();
  for (const [outcome, status, reason, retryAtMs = null] of [
    [{ ok: false, status: 'blocked', blockedByPolicy: true }, 'blocked', 'direct_query_disabled'],
    [{ ok: false, status: 'backoff', retryAtMs: 4900 }, 'backoff', 'rate_limited_429', 4900],
    [{ ok: false, httpStatus: 429, retryAfterMs: 3000 }, 'backoff', 'rate_limited_429', 4000],
    [{ ok: true, status: 'unchanged' }, 'unchanged', null],
    [{ status: 'stale_discarded' }, 'skipped', 'stale_discarded'],
    [{ authInvalid: true }, 'failed', 'auth_invalid']
  ]) {
    state.refresh = async (email) => {
      assert.equal(email, backup.email);
      return { ...outcome, error: secret, diagnostics: { path: privatePath } };
    };
    const result = await adapter.refreshQuota({ accountId: 'backup' });
    assert.equal(result.status, status);
    assert.equal(result.reason, reason);
    assert.equal(result.retryAtMs, retryAtMs);
    assert.equal(result.account.accountId, 'backup');
    assertRedacted(result);
  }
  assert.deepEqual(await adapter.refreshQuota({ accountId: 'missing' }), {
    schemaVersion: 1, accountId: '', status: 'failed', reason: 'account_not_found',
    retryAtMs: null, account: null
  });
});

function assertHandoff(value, email) {
  const url = new URL(value);
  assert.equal(url.origin, 'https://accounts.google.com');
  assert.equal(url.pathname, '/AccountChooser');
  assert.equal(url.searchParams.get('Email'), email);
  assert.equal(url.searchParams.get('continue'), 'https://antigravity.google.com/');
}

test('short-circuits the active account and checks blocks and Desktop before credential writes', async () => {
  const { state, adapter } = harness({ existsSync: () => false });
  state.switch = () => assert.fail('Credential write invoked');
  const active = await adapter.switchAccount({ accountId: 'active' });
  assert.equal(active.status, 'already_active');
  assertHandoff(active.handoffUrl, primary.email);
  assert.ok(!state.events.includes('resolve-executable'));
  for (const [patch, blockReason, reason] of [
    [{ suspended: true }, 'suspended', 'account_suspended'],
    [{ authInvalid: true }, 'auth_invalid', 'target_auth_invalid'],
    [{ hasRefreshToken: false }, 'missing_refresh_token', 'missing_target_refresh_token'],
    [{}, null, 'desktop_executable_not_found']
  ]) {
    state.overview.accounts[1] = { ...backup, ...patch };
    const overview = await adapter.getOverview();
    assert.equal(overview.accounts[1].switchBlockReason, blockReason);
    const result = await adapter.switchAccount({ accountId: 'backup' });
    assert.equal(result.status, 'blocked');
    assert.equal(result.reason, reason);
    assert.equal(result.handoffUrl, null);
  }
});

test('Desktop executable preflight rejects an existing directory before touching credentials', async () => {
  const { state, adapter } = harness({ existsSync: undefined });
  state.desktopExecutable = __dirname;
  state.switch = () => assert.fail('A directory must not pass credential preflight');
  const result = await adapter.switchAccount({ accountId: 'backup' });
  assert.equal(result.status, 'blocked');
  assert.equal(result.reason, 'desktop_executable_not_found');
  assert.equal(result.rollback, 'not_needed');
});

test('confirmation is bound to the source and target, expires after 120s, and is consumed even on failure', async () => {
  const { state, adapter } = harness();
  let confirmedAttempts = 0;
  state.switch = async (email, opts) => {
    assert.equal(email, backup.email);
    assert.equal(opts.trigger, 'manual');
    assert.equal(opts.warnIfActiveUnrecoverable, true);
    if (!opts.confirmSwitchWithoutBackup) return { requiresConfirm: true, reason: 'active_account_missing_credential' };
    confirmedAttempts++;
    return { ok: false, rolledBack: true, error: secret };
  };

  const confirm = await adapter.switchAccount({ accountId: 'backup' });
  assert.deepEqual(confirm, {
    schemaVersion: 1, status: 'confirmation_required', reason: 'active_account_missing_credential',
    targetEmail: backup.email, handoffUrl: null, confirmationId: confirm.confirmationId, rollback: 'not_needed'
  });
  assert.ok(confirm.confirmationId);
  const supplied = { accountId: 'backup', confirmationId: confirm.confirmationId };
  assert.equal((await adapter.switchAccount({ ...supplied, accountId: 'third' })).reason, 'invalid_confirmation_id');
  const previous = state.active;
  state.active = { email: third.email };
  assert.equal((await adapter.switchAccount(supplied)).reason, 'invalid_confirmation_id');
  state.active = previous;
  assert.equal((await adapter.switchAccount(supplied)).rollback, 'reported_restored');
  assert.equal((await adapter.switchAccount(supplied)).reason, 'invalid_confirmation_id');
  const newConfirm = await adapter.switchAccount({ accountId: 'backup' });
  state.now += 120_000;
  assert.equal((await adapter.switchAccount({ ...supplied, confirmationId: newConfirm.confirmationId })).reason, 'invalid_confirmation_id');
  assert.equal(confirmedAttempts, 1);
});

test('binds confirmation to the manager source and rechecks it immediately before credential write', async () => {
  const { state, adapter } = harness();
  let credentialWrites = 0;
  let confirmedCalls = 0;
  state.switch = async (email, opts) => {
    if (!opts.confirmSwitchWithoutBackup) {
      assert.equal(opts.preCommitCheck, undefined);
      return { requiresConfirm: true, reason: 'active_account_missing_credential', fromEmail: ' THIRD@EXAMPLE.TEST ' };
    }
    confirmedCalls++;
    assert.equal(typeof opts.preCommitCheck, 'function');
    assert.deepEqual(await opts.preCommitCheck({ phase: 'before_credential_write', preActiveEmail: third.email }), { ok: true });
    assert.deepEqual(await opts.preCommitCheck({ phase: 'before_restart', preActiveEmail: primary.email }), { ok: true });
    // Simulate Desktop switching to another account while Viewer still holds stale preActiveEmail.
    state.active = { email: primary.email };
    const staleCheck = await opts.preCommitCheck({ phase: 'before_credential_write', preActiveEmail: third.email });
    assert.equal(staleCheck.ok, false);
    assert.equal(staleCheck.reason, 'source_account_changed');
    state.active = { email: third.email };
    const check = await opts.preCommitCheck({ phase: 'before_credential_write', preActiveEmail: primary.email });
    if (check.ok) credentialWrites++;
    return { ...check, abortedBeforeWrite: true };
  };
  const first = await adapter.switchAccount({ accountId: 'backup' });
  const args = { accountId: 'backup', confirmationId: first.confirmationId };
  assert.equal(first.status, 'confirmation_required');
  assert.equal((await adapter.switchAccount(args)).reason, 'invalid_confirmation_id');
  assert.equal(confirmedCalls, 0);
  state.active = { email: third.email };
  const raced = await adapter.switchAccount(args);
  assert.equal(raced.status, 'blocked');
  assert.equal(raced.reason, 'source_account_changed');
  assert.equal(raced.rollback, 'not_needed');
  assert.equal(confirmedCalls, 1);
  assert.equal(credentialWrites, 0);
  assert.ok(!state.events.includes('ready'));
  assert.equal((await adapter.switchAccount(args)).reason, 'invalid_confirmation_id');
});

test('staging failure reaches the manager rollback path with a safe error', async () => {
  const { state, adapter } = harness({ stageRestartWorker: async () => { throw new Error(privatePath); } });
  state.switch = async (email, { restartClient }) => {
    state.events.push('write');
    assert.deepEqual(await restartClient(), { supported: true, ok: false, error: 'Restart worker could not be staged.' });
    state.events.push('rollback');
    return { ok: false, rolledBack: true, error: secret };
  };
  const result = await adapter.switchAccount({ accountId: 'backup' });
  assert.equal(result.status, 'failed');
  assert.equal(result.reason, 'worker_stage_failed');
  assert.equal(result.rollback, 'reported_restored');
  assert.deepEqual(state.events.slice(-3), ['resolve-executable', 'write', 'rollback']);
  assertRedacted(result);
});

test('aborts a ready worker if the credential switch fails and never exposes a go callback', async () => {
  const { state, adapter } = harness();
  state.switch = async (email, { restartClient }) => {
    assert.equal((await restartClient()).ok, true);
    return { ok: false, rolledBack: false, error: privatePath };
  };
  const result = await adapter.switchAccount({ accountId: 'backup' });
  assert.equal(result.status, 'failed');
  assert.equal(result.rollback, 'unconfirmed');
  assert.equal(result.afterResponseFlushed, undefined);
  assert.deepEqual(state.events.slice(-2), ['ready', 'abort']);
});

test('a worker that dies before the manager returns cannot produce restart_scheduled', async () => {
  const { state, adapter } = harness();
  state.switch = async (email, { restartClient }) => {
    assert.equal((await restartClient()).ok, true);
    state.workerAlive = false;
    return { ok: true, restartPending: true };
  };
  const result = await adapter.switchAccount({ accountId: 'backup' });
  assert.equal(result.status, 'failed');
  assert.equal(result.reason, 'worker_stage_failed');
  assert.equal(result.rollback, 'unconfirmed');
  assert.equal(result.afterResponseFlushed, undefined);
  assert.deepEqual(state.events.slice(-2), ['ready', 'abort']);
  assert.match(state.restartIssues[0], /rollback is unconfirmed/);
});

test('worker death during response flush aborts the staged restart and reports unconfirmed rollback', async () => {
  const { state, adapter } = harness();
  const switched = await adapter.switchAccount({ accountId: 'backup' });
  assert.equal(switched.result.status, 'restart_scheduled');
  state.workerAlive = false;
  assert.equal(switched.afterResponseFlushed(), false);
  assert.deepEqual(state.events.slice(-2), ['ready', 'abort']);
  assert.equal(state.restartIssues.length, 1);
  assert.match(state.restartIssues[0], /unavailable when the switch response flushed/);
  assert.deepEqual((await adapter.getOverview()).switchState, {
    status: 'failed', targetEmail: backup.email, rollback: 'unconfirmed', messageCode: 'switch_aborted'
  });
});

test('unreleased switches require matching live reconciliation before another switch', async () => {
  const { state, adapter } = harness();
  state.switch = async (email, { restartClient, nowMs }) => {
    state.overview.pendingRestartTargetEmail = email;
    state.overview.autoSwitchStatus = {
      lastResult: { ok: false, restartPending: true, toEmail: email, atMs: nowMs }
    };
    return { ok: (await restartClient()).ok, restartPending: true };
  };
  const staged = await adapter.switchAccount({ accountId: 'backup' });
  assert.equal((await adapter.getOverview()).switchState.status, 'restart_pending');
  assert.equal(staged.abortRestart(), true);
  const failed = { status: 'failed', targetEmail: backup.email, rollback: 'unconfirmed', messageCode: 'switch_aborted' };
  const last = state.overview.autoSwitchStatus.lastResult;
  assert.deepEqual((await adapter.getOverview()).switchState, failed);
  assert.equal((await adapter.switchAccount({ accountId: 'third' })).reason, 'switch_aborted');
  assert.ok(!state.events.includes('go'));

  // The running host still uses the original account while disk has the target.
  state.overview.pendingRestartTargetEmail = null;
  last.restartPending = false;
  last.rolledBack = true;
  state.active.sources.dbEmail = backup.email;
  assert.deepEqual((await adapter.getOverview()).switchState, failed);
  state.active.sources.dbEmail = primary.email;
  last.atMs--;
  assert.deepEqual((await adapter.getOverview()).switchState, failed);
  last.atMs++;
  assert.deepEqual((await adapter.getOverview()).switchState, { ...failed, rollback: 'reported_restored' });

  const next = await adapter.switchAccount({ accountId: 'third' });
  assert.equal(next.result.status, 'restart_scheduled');
  next.abortRestart();
  state.overview.pendingRestartTargetEmail = null;
  Object.assign(state.overview.autoSwitchStatus.lastResult, { ok: true, verifiedEffective: true, restartPending: false });
  state.active = { email: third.email, sources: { hostEmail: third.email } };
  assert.deepEqual((await adapter.getOverview()).switchState, {
    status: 'verified', targetEmail: third.email, rollback: 'not_needed', messageCode: null
  });
  assert.equal((await adapter.switchAccount({ accountId: 'third' })).status, 'already_active');
  adapter.close();
});

test('failure to submit go after a successful liveness check is reported', async () => {
  let aborted = false;
  const { state, adapter } = harness({
    stageRestartWorker: async () => ({
      isAlive: () => true,
      sendGo: () => false,
      abort: () => { aborted = true; }
    })
  });
  const switched = await adapter.switchAccount({ accountId: 'backup' });
  assert.equal(switched.afterResponseFlushed(), false);
  assert.equal(aborted, true);
  assert.match(state.restartIssues[0], /rollback is unconfirmed/);
});

test('serializes store operations, rejects simultaneous switches and commits each worker once', async () => {
  const { state, adapter } = harness();
  const refreshStarted = Promise.withResolvers();
  const finishRefresh = Promise.withResolvers();
  state.refresh = async () => {
    refreshStarted.resolve();
    await finishRefresh.promise;
    state.events.push('refresh-finished');
    return { ok: true };
  };
  const refresh = adapter.refreshQuota({ accountId: 'active' });
  await refreshStarted.promise;
  const switching = adapter.switchAccount({ accountId: 'backup' });
  assert.equal((await adapter.switchAccount({ accountId: 'third' })).reason, 'concurrent_in_flight');
  assert.ok(!state.events.includes('resolve-executable'));
  finishRefresh.resolve();
  await refresh;
  const success = await switching;
  assert.deepEqual(state.events.slice(-6), ['refresh-finished', 'read', 'detect', 'read', 'resolve-executable', 'ready']);
  assert.equal(success.result.status, 'restart_scheduled');
  assert.equal(success.result.rollback, 'not_needed');
  assertHandoff(success.result.handoffUrl, backup.email);
  assertRedacted(success.result);
  assert.equal((await adapter.switchAccount({ accountId: 'third' })).reason, 'concurrent_in_flight');
  assert.equal(success.afterResponseFlushed(), true);
  const second = await adapter.switchAccount({ accountId: 'third' });
  success.afterResponseFlushed();
  assert.equal(state.events.filter((event) => event === 'go').length, 1);
  adapter.close();
  second.afterResponseFlushed();
  assert.deepEqual(state.events.slice(-2), ['ready', 'abort']);
  assert.match(state.restartIssues[0], /Transport closed before the pending switch response could be flushed/);
});
