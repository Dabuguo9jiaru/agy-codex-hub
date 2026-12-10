'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { setImmediate: yieldTurn } = require('node:timers/promises');
const test = require('node:test');
const { evaluateGeminiEligibility, rankAutoSwitchCandidates } = require('../../codex_mcp/agy/auto-switch.cjs');
const { detectQuotaBlock, probeLanguageServer } = require('../../codex_mcp/agy/quota-block-detector.cjs');
const { createViewerAdapter } = require('../../codex_mcp/agy/viewer-adapter.cjs');

const hour = 3_600_000;
const day = 24 * hour;
const start = 1_800_000_000_000;
const primary = 'first@example.test';
const backup = 'backup@example.test';
const sensitive = 'private-sample-trajectory';
const window = (remainingPct, resetAtMs, isResetPassed = false) => ({ remainingPct, resetAtMs, isResetPassed });
const pool = (weekly, fiveHour) => ({ poolKey: 'shared_gemini_main', weekly, fiveHour });
const usable = (resetAtMs = start + 2 * day) => pool(window(75, resetAtMs), window(92, start + hour));
const candidate = (id, gemini = usable()) => ({
  accountId: id, email: `${id}@example.test`, switchable: true, isActive: false, pools: [gemini]
});

test('Gemini eligibility uses both windows and requires a new weekly reading after reset', () => {
  for (const [weekly, short, reasonCode] of [
    [window(0, start + day), window(92, start + hour), 'gemini_weekly_exhausted'],
    [window(0, start - 1), window(92, start + hour), 'weekly_reset_needs_refresh'],
    [window(0, null, true), window(92, start + hour), 'gemini_weekly_exhausted'],
    [window(0, start + day, true), window(92, start + hour), 'gemini_weekly_exhausted'],
    [window(0, null), window(92, start + hour), 'gemini_weekly_exhausted'],
    [window(20, start), window(92, start + hour), 'weekly_cycle_expired'],
    [window(20, start + day), window(0, start), null],
    [window(20, start + day), window(0, null, true), 'gemini_five_hour_exhausted'],
    [window(20, start + day), { remainingPct: 0, isResetPassed: true }, 'gemini_five_hour_exhausted'],
    [window(20, start + day), window(0, start + hour, true), 'gemini_five_hour_exhausted'],
    [window(20, start + day), window(0, start + hour), 'gemini_five_hour_exhausted'],
    [window(20, null), window(0, null), 'gemini_five_hour_exhausted'],
    [window(0.001, null), window(0.001, null), null],
    [window(null, start + day), window(92, start + hour), 'missing_gemini_quota'],
    [window(20, start + day), window(NaN, start + hour), 'missing_gemini_quota']
  ]) {
    const result = evaluateGeminiEligibility(candidate('sample', pool(weekly, short)), start);
    assert.equal(result.eligible, reasonCode === null);
    assert.equal(result.reasonCode, reasonCode);
    assert.equal(result.needsRefresh, ['weekly_reset_needs_refresh', 'weekly_cycle_expired'].includes(reasonCode));
  }
  assert.equal(evaluateGeminiEligibility({ pools: [] }, start).reasonCode, 'missing_gemini_quota');
});

test('earliest reset precedes unrounded balances, while accountId stabilizes exact ties', () => {
  const make = (id, { weekly = start + 2 * day, short = start + hour, pct = 40, shortPct = 40 } = {}) =>
    candidate(id, pool(window(pct, weekly), window(shortPct, short)));
  for (const [first, second, selectionReason] of [
    [make('a'), make('b', { weekly: start + 3 * day, pct: 100 }), 'earliest_weekly_reset'],
    [make('a'), make('b', { weekly: null }), 'earliest_weekly_reset'],
    [make('a'), make('b', { short: start + 2 * hour }), 'earliest_five_hour_reset'],
    [make('a', { pct: 40.01 }), make('b'), 'highest_weekly_balance'],
    [make('a', { shortPct: 40.01 }), make('b'), 'highest_five_hour_balance']
  ]) {
    const ranked = rankAutoSwitchCandidates([second, first], null, start);
    assert.equal(ranked[0].accountId, 'a');
    assert.equal(ranked[0].selectionReason, selectionReason);
  }
  assert.deepEqual(rankAutoSwitchCandidates([make('b'), make('a')], null, start).map(({ accountId }) => accountId), ['a', 'b']);
  assert.deepEqual(rankAutoSwitchCandidates([
    make('b'), { ...make('unavailable'), switchable: false }, make('active'),
    candidate('empty', pool(window(0, start + day), window(92, start + hour)))
  ], 'ACTIVE@example.test', start), [{
    accountId: 'b', email: 'b@example.test', weeklyResetAtMs: start + 2 * day,
    fiveHourResetAtMs: start + hour, selectionReason: 'only_candidate'
  }]);
});

test('default Language Server probe uses the real summary and paginated steps shapes', async () => {
  const calls = [];
  const result = await probeLanguageServer({
    nowMs: start, failureWindowMs: 120_000, includeActive: true,
    localApi: { connect: async () => ({ rpc: async (method, options) => {
      calls.push([method, options]);
      if (method === 'GetAllCascadeTrajectories') {
        return { trajectorySummaries: {
          'recent-id': { lastModifiedTime: new Date(start).toISOString(), stepCount: 103 },
          'old-running': { lastModifiedTime: new Date(start - 2 * hour).toISOString(), status: 'CASCADE_RUN_STATUS_RUNNING' }
        } };
      }
      if (method === 'GetCascadeTrajectorySteps') return { steps: [{ userInput: {} }] };
      if (method === 'GetUserStatus') return { userStatus: { email: primary } };
    } }) }
  });
  assert.deepEqual(calls, [
    ['GetUserStatus', {}],
    ['GetAllCascadeTrajectories', {}],
    ['GetCascadeTrajectorySteps', { cascadeId: 'recent-id', stepOffset: 23, trajectoryVerbosity: 1 }]
  ]);
  assert.equal(result.trajectories[0].stepOffset, 23);
  assert.equal(result.trajectories[1].status, 'CASCADE_RUN_STATUS_RUNNING');
  assert.equal(result.activeEmail, primary);
});

const input = () => ({ userInput: { text: 'private conversation contents' } });
const error = (message = 'Gemini quota exceeded private error details', index = 14, atMs = start) => ({
  timestamp: atMs,
  metadata: { sourceTrajectoryStepInfo: { stepIndex: index } },
  errorMessage: { error: { modelErrorMessage: message } }
});
const trajectory = (steps = [input(), error()], patch = {}) => ({
  id: sensitive, lastModifiedMs: start, status: 'CASCADE_RUN_STATUS_IDLE', steps, ...patch
});

function harness(t, overrides = {}) {
  const dataDir = overrides.dataDir || fs.mkdtempSync(path.join(__dirname, 'scratch-auto-'));
  if (!overrides.dataDir) t.after(() => fs.rmSync(dataDir, { recursive: true, force: true }));
  const file = path.join(dataDir, 'switcher-config.json');
  const state = {
    now: start, active: primary, live: primary, viewerAutoSwitch: false, saved: true,
    source: 'host_live', trajectories: [], snapshots: [], attempts: [], events: [],
    activeQuota: usable(start + 3 * day), targetQuota: usable(), targetUpdated: start
  };
  let timer;
  const rawGemini = (gemini) => ({
    pools: gemini ? [{ poolKey: gemini.poolKey, buckets: [
      { windowKey: 'weekly', ...gemini.weekly }, { windowKey: '5h', ...gemini.fiveHour }
    ] }] : []
  });
  const records = () => [{
    accountId: 'first', email: primary, hasRefreshToken: state.saved,
    lastQuotaUpdatedAtMs: state.activeUpdated === undefined ? state.now : state.activeUpdated,
    quotaSnapshot: rawGemini(state.activeQuota), credential: { refreshToken: 'private refresh token' }
  }, {
    accountId: 'backup', email: backup, hasRefreshToken: true, lastQuotaUpdatedAtMs: state.targetUpdated,
    quotaSnapshot: rawGemini(state.targetQuota)
  }];
  const adapter = createViewerAdapter({
    dataDir,
    nowFn: () => state.now,
    setTimeoutFn(callback, ms) {
      assert.equal(timer, undefined);
      assert.equal(ms, 5_000);
      timer = callback;
      return callback;
    },
    clearTimeoutFn() { timer = undefined; },
    viewerModules: {
      accounts: { getSharedAccountsManager: () => ({
        detectCurrentActiveAccount: async () => ({
          email: state.active, source: state.source, accountScopeKey: state.active === primary ? 'first' : 'backup'
        }),
        getOverviewState: () => ({
          accounts: records(), activeAccountEmail: state.active, activeAccountScopeKey: state.active === primary ? 'first' : 'backup',
          autoSwitch: { enabled: state.viewerAutoSwitch }
        }),
        async switchActiveAccount(target, opts) {
          state.attempts.push({ target, trigger: opts.trigger });
          const args = { preActiveEmail: state.active };
          if (opts.preCommitCheck) {
            const check = await opts.preCommitCheck({ ...args, phase: 'before_credential_write' });
            if (!check.ok) return { ...check, abortedBeforeWrite: true };
          }
          state.events.push('credentials-written');
          if (opts.preCommitCheck) {
            const check = await opts.preCommitCheck({ ...args, phase: 'before_restart' });
            if (!check.ok) return { ...check, rolledBack: true };
          }
          const ready = await opts.restartClient();
          if (!ready.ok) state.events.push('credentials-restored');
          else state.beforeManagerCommit?.();
          return { ok: ready.ok, restartPending: ready.ok, rolledBack: !ready.ok };
        }
      }) },
      collector: {
        getPluginSettings: () => ({ directBackupAccountQuotaQueryEnabled: false }),
        fetchQuotaSnapshotFromHost: async (args) => {
          state.snapshots.push(args);
          return {
            ok: true, accountScopeKey: state.snapshotScope ?? 'first',
            snapshot: rawGemini(state.liveQuota)
          };
        }
      },
      launcher: {
        resolveDesktopExecutable: () => 'C:/private/path/Antigravity.exe',
        relaunchDesktopHost: () => assert.fail('Real host relaunch')
      }
    },
    isExecutableFile: () => true,
    probeTrajectories: async (args) => {
      if (state.onProbe) await state.onProbe(args);
      return { trajectories: state.trajectories, activeEmail: state.live };
    },
    stageRestartWorker: async ({ delayMs }) => {
      state.events.push(`staging:${delayMs}`);
      if (state.stageGate) await state.stageGate.promise;
      return {
        isAlive: () => true,
        sendGo(_onWriteError, onWritten) {
          state.beforeGo?.();
          state.events.push('go');
          onWritten?.();
          return true;
        },
        abort() { state.events.push('abort'); }
      };
    },
    ...overrides
  });
  t.after(() => adapter.close());

  async function settle() {
    for (let turn = 0; turn < 100 && timer === undefined; turn++) await yieldTurn();
    assert.equal(typeof timer, 'function', 'poll did not settle and schedule its next tick');
  }

  async function advance(ms = 5000) {
    await settle();
    state.now += ms;
    const callback = timer;
    timer = undefined;
    await callback();
  }

  async function overview() {
    return (await adapter.getOverview({ includeAutoSwitch: true })).autoSwitch;
  }

  return {
    adapter, state, dataDir, file, settle, advance, overview,
    config: () => JSON.parse(fs.readFileSync(file, 'utf8'))
  };
}

test('two consecutive unresolved polls, persisted deduplication, cooldown and private state', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory()];
  assert.equal(h.adapter.setAutoSwitch({ enabled: true }).autoSwitch.enabled, true);
  await h.settle();
  assert.equal((await h.overview()).reasonCode, 'quota_block_unconfirmed');
  assert.equal(h.state.attempts.length, 0);
  h.state.trajectories = [];
  await h.advance();
  h.state.trajectories = [trajectory()];
  await h.advance();
  assert.equal(h.state.attempts.length, 0);
  await h.advance();
  assert.deepEqual(h.state.events, ['credentials-written', 'staging:0', 'go']);
  assert.deepEqual(h.config().handledEvents, [`${sensitive}:14`]);
  const committed = await h.overview();
  assert.equal(committed.status, 'cooldown');
  assert.equal(committed.cooldownUntilMs, h.state.now + 180_000);
  assert.deepEqual(committed.lastEvent, {
    trigger: 'quota_blocked', atMs: h.state.now, targetEmail: backup, outcome: 'restart_scheduled', reasonCode: null
  });
  for (const secret of [sensitive, 'private error details', 'private conversation contents', 'private refresh token', 'C:/private']) {
    assert.ok(!JSON.stringify(committed).includes(secret));
  }
  h.state.trajectories = [trajectory([input(), error(undefined, 15)], { lastModifiedMs: h.state.now })];
  await h.advance();
  assert.equal(h.state.attempts.length, 1);
  h.adapter.close();

  const reopened = harness(t, { dataDir: h.dataDir });
  reopened.state.now = committed.cooldownUntilMs + 1;
  reopened.state.targetUpdated = reopened.state.now;
  reopened.state.trajectories = [trajectory(undefined, { lastModifiedMs: reopened.state.now })];
  await reopened.settle();
  await reopened.advance();
  assert.equal(reopened.state.attempts.length, 0);
  assert.deepEqual(reopened.config().handledEvents, [`${sensitive}:14`]);
});

test('Codex starting during precommit defers the switch and leaves the quota event retryable', async (t) => {
  let busy = false;
  const h = harness(t, { isCodexBusy: () => busy });
  h.state.trajectories = [trajectory()];
  h.adapter.setAutoSwitch({ enabled: true });
  await h.settle();
  h.state.onProbe = (args) => { if (args.identityOnly) busy = true; };
  await h.advance();
  assert.equal(h.state.attempts.length, 1);
  assert.deepEqual(h.state.events, []);
  assert.equal((await h.overview()).reasonCode, 'deferred_codex_busy');
  assert.deepEqual(h.config().handledEvents, []);
  assert.equal(h.config().cooldownUntilMs, null);
  await h.advance();
  assert.equal(h.state.attempts.length, 1);
  h.state.onProbe = undefined;
  busy = false;
  await h.advance();
  assert.equal(h.state.attempts.length, 1);
  await h.advance();
  assert.deepEqual(h.state.events, ['credentials-written', 'staging:0', 'go']);
});

test('successful commit caps persisted handled events at 100 and leaves no temporary files', async (t) => {
  const initial = harness(t);
  const handledEvents = Array.from({ length: 100 }, (_, index) => `old-${index}:1`);
  fs.writeFileSync(initial.file, JSON.stringify({ handledEvents }));
  initial.adapter.close();
  const restarted = harness(t, { dataDir: initial.dataDir });
  restarted.state.trajectories = [trajectory()];
  restarted.adapter.setAutoSwitch({ enabled: true });
  await restarted.advance();
  assert.deepEqual(restarted.config().handledEvents, [...handledEvents.slice(1), `${sensitive}:14`]);
  assert.deepEqual(fs.readdirSync(initial.dataDir), ['switcher-config.json']);
});

test('recovered, old, canceled, authentication and non-Gemini errors never trigger', async (t) => {
  const h = harness(t);
  h.state.liveQuota = pool(window(0, start + day), window(92, start + hour));
  h.state.trajectories = [
    trajectory([input(), error(), { plannerResponse: { text: 'successful retry' } }], { id: 'recovered' }),
    trajectory([input(), error(), input()], { id: 'new-turn' }),
    trajectory(undefined, { id: 'old', lastModifiedMs: start - 2 * hour }),
    trajectory([input(), error('Gemini quota exceeded; request canceled')], { id: 'cancelled' }),
    trajectory([input(), error('Gemini quota exceeded: permission_denied')], { id: 'auth' }),
    trajectory([input(), { ...error('Claude quota exceeded'), model: 'claude-sonnet' }], { id: 'different-model' })
  ];
  h.adapter.setAutoSwitch({ enabled: true });
  await h.advance();
  assert.equal(h.state.snapshots.length, 0);
  assert.deepEqual(h.state.attempts, []);
});

test('non-Gemini evidence, transient errors, stale steps and cancellation never corroborate quota blocks', async () => {
  let quotaReads = 0;
  const options = {
    nowMs: start, failureWindowMs: 120_000,
    hostQuotaExhausted: async () => { quotaReads++; return true; }
  };
  for (const [step, patch] of [
    [error('Claude Opus quota exceeded'), {}],
    [{ ...error('Gemini quota exceeded'), modelId: 'gpt-4o' }, {}],
    [{ ...error('Gemini quota exceeded'), errorMessage: { error: {
      modelErrorMessage: 'Gemini quota exceeded', shortError: 'Sonnet response', fullError: 'Anthropic limit'
    } } }, {}],
    [error('Unexpected failure'), {}],
    [error('Gemini service temporarily unavailable with 503'), {}],
    [error('Gemini request failed with ECONNRESET'), {}],
    [{ ...error(), metadata: { completedAt: new Date(start - 120_001).toISOString() } }, {}],
    [{ ...error(), metadata: { createdAt: start - 2 * hour } }, {}],
    [{ ...error(), timestamp: start - 2 * hour }, {}],
    [{ ...error(), metadata: { status: 'CORTEX_STEP_STATUS_CANCELLED' }, status: 'FAILED' }, {}],
    [{ ...error(), status: 'ABORTED' }, {}],
    [error('Gemini quota exceeded then interrupted'), {}],
    [error(), { status: 'CASCADE_RUN_STATUS_CANCELED' }]
  ]) {
    const result = await detectQuotaBlock([trajectory([input(), step], patch)], options);
    assert.equal(result.eventKey, null, JSON.stringify({ step, patch }));
  }
  assert.equal(quotaReads, 0);
  const valid = await detectQuotaBlock([trajectory([input(), error('Gemini request stopped')])], options);
  assert.equal(valid.eventKey, `${sensitive}:14`);
  assert.equal(quotaReads, 1);
});

test('another running trajectory vetoes restart and the live precommit rechecks idle status', async (t) => {
  const h = harness(t);
  const running = trajectory([], { id: 'other', status: 'CASCADE_RUN_STATUS_RUNNING', lastModifiedMs: start - 2 * hour });
  h.state.trajectories = [trajectory(), running];
  h.adapter.setAutoSwitch({ enabled: true });
  await h.advance();
  assert.equal((await h.overview()).status, 'waiting_idle');
  assert.equal(h.state.attempts.length, 0);
  h.state.trajectories = [trajectory()];
  h.state.onProbe = ({ includeActive }) => {
    if (includeActive) h.state.trajectories = [trajectory(), running];
  };
  await h.advance();
  assert.equal(h.state.attempts.length, 1);
  assert.deepEqual(h.state.events, []);
  assert.equal((await h.overview()).reasonCode, 'generation_in_progress');
});

test('an ambiguous error requires same-account live quota exhaustion in an unexpired window', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory([input(), error('Gemini request stopped')])];
  h.state.liveQuota = pool(window(0, start - 1), window(92, start + hour));
  h.adapter.setAutoSwitch({ enabled: true });
  await h.advance();
  assert.equal(h.state.attempts.length, 0);
  h.state.liveQuota = pool(window(0, start + day), window(92, start + hour));
  h.state.snapshotScope = 'different';
  await h.advance();
  await h.advance();
  assert.equal(h.state.attempts.length, 0);
  h.state.snapshotScope = 'first';
  await h.advance();
  await h.advance();
  assert.equal(h.state.events.at(-1), 'go');
  assert.ok(h.state.snapshots.length >= 6);
  assert.ok(h.state.snapshots.every(({ expectedAccountScopeKey, force }) => expectedAccountScopeKey === 'first' && force));
});

test('proactive requires 30 seconds continuously idle and a weekly reset at least 12 hours earlier', async (t) => {
  const h = harness(t);
  h.state.targetQuota = usable(start + 3 * day - 12 * hour + 1);
  h.adapter.setAutoSwitch({ enabled: true, proactiveEarliestReset: true });
  await h.advance(30_000);
  assert.equal(h.state.attempts.length, 0);
  h.state.targetQuota = usable(start + 3 * day - 12 * hour);
  h.state.trajectories = [trajectory([], { status: 'CASCADE_RUN_STATUS_RUNNING' })];
  await h.advance();
  h.state.trajectories = [];
  await h.advance();
  await h.advance(10_000);
  await h.advance(10_000);
  await h.advance(9_999);
  assert.equal((await h.overview()).reasonCode, 'idle_required');
  await h.advance(1);
  const state = await h.overview();
  assert.equal(state.lastEvent.trigger, 'proactive_earliest_reset');
  assert.equal(h.state.events.at(-1), 'go');
  h.state.active = h.state.live = backup;
  await h.advance();
  assert.equal((await h.overview()).lastEvent.outcome, 'verified');
  await h.advance(180_000);
  await h.advance(30_000);
  assert.equal(h.state.attempts.length, 1);
  assert.equal(h.config().cooldownUntilMs, state.cooldownUntilMs);
});

test('missing and unknown LS statuses veto both modes, and isolated idle samples cannot count as continuous', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory(), trajectory([], { id: 'unknown', status: undefined })];
  h.adapter.setAutoSwitch({ enabled: true, proactiveEarliestReset: true });
  await h.advance();
  assert.equal((await h.overview()).reasonCode, 'idle_unverified');
  assert.deepEqual(h.state.attempts, []);
  h.state.trajectories = [trajectory([], { status: 'CASCADE_RUN_STATUS_OTHER' })];
  await h.advance();
  assert.equal((await h.overview()).reasonCode, 'idle_unverified');
  h.state.trajectories = [];
  await h.advance();
  await h.advance(30_000);
  assert.equal((await h.overview()).reasonCode, 'idle_required');
  assert.deepEqual(h.state.attempts, []);
  for (let count = 0; count < 6; count++) await h.advance();
  assert.equal(h.state.events.at(-1), 'go');
});

test('proactive switching requires a fresh active snapshot at decision and at precommit', async (t) => {
  const h = harness(t);
  h.state.activeUpdated = null;
  h.adapter.setAutoSwitch({ enabled: true, proactiveEarliestReset: true });
  for (let count = 0; count < 6; count++) await h.advance();
  assert.deepEqual(h.state.attempts, []);
  h.state.activeUpdated = h.state.now - 300_001;
  await h.advance();
  assert.deepEqual(h.state.attempts, []);
  h.state.activeUpdated = h.state.now;
  h.state.onProbe = ({ identityOnly }) => {
    if (identityOnly) h.state.activeUpdated = h.state.now - 300_001;
  };
  await h.advance();
  assert.equal((await h.overview()).lastEvent.reasonCode, 'target_not_eligible');
  assert.deepEqual(h.state.events, []);
});

test('precommit checks live identity before the final idle probe, including after quota corroboration', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory([input(), error('Gemini request stopped')])];
  h.state.liveQuota = pool(window(0, start + day), window(92, start + hour));
  const calls = [];
  h.state.onProbe = ({ identityOnly, summariesOnly }) => {
    if (identityOnly) calls.push('identity');
    else if (summariesOnly) {
      calls.push('idle');
      h.state.trajectories.push(trajectory([], { id: 'new-task', status: 'CASCADE_RUN_STATUS_RUNNING' }));
    } else calls.push('trajectories');
  };
  h.adapter.setAutoSwitch({ enabled: true });
  await h.advance();
  assert.deepEqual(calls, ['trajectories', 'trajectories', 'identity', 'trajectories', 'idle']);
  assert.equal((await h.overview()).reasonCode, 'generation_in_progress');
  assert.deepEqual(h.state.events, []);
});

test('Viewer conflict, missing outgoing credential, and stale target prevent automatic writes', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory()];
  h.state.viewerAutoSwitch = true;
  h.adapter.setAutoSwitch({ enabled: true });
  await h.settle();
  assert.equal((await h.overview()).reasonCode, 'viewer_auto_switch_enabled');
  assert.equal((await h.overview()).status, 'watching');
  h.state.viewerAutoSwitch = false;
  h.state.saved = false;
  await h.advance();
  assert.equal((await h.overview()).status, 'error');
  assert.equal((await h.overview()).reasonCode, 'active_account_missing_credential');
  h.state.saved = true;
  h.state.targetUpdated = start - 300_001;
  await h.advance();
  await h.advance();
  const state = await h.overview();
  assert.equal(state.reasonCode, 'candidate_quota_stale');
  assert.equal(state.nextCandidate.accountId, 'backup');
  assert.equal(h.state.attempts.length, 0);
});

test('live source account change during precommit vetoes credentials and an external change starts cooldown', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory()];
  h.adapter.setAutoSwitch({ enabled: true });
  await h.settle();
  h.state.live = backup;
  await h.advance();
  assert.deepEqual(h.state.events, []);
  assert.equal((await h.overview()).lastEvent.reasonCode, 'source_account_changed');
  h.state.active = backup;
  await h.advance();
  assert.equal((await h.overview()).cooldownUntilMs, h.state.now + 180_000);
});

test('external source changes observed while disabled still set cooldown', async (t) => {
  const h = harness(t);
  await h.overview();
  h.state.active = h.state.live = backup;
  const observed = await h.overview();
  assert.equal(observed.status, 'disabled');
  assert.equal(observed.cooldownUntilMs, start + 180_000);
  assert.equal(h.adapter.setAutoSwitch({ enabled: true }).autoSwitch.status, 'cooldown');
  await h.settle();
  assert.equal(h.state.attempts.length, 0);
});

test('closing during a probe discards late results and never schedules another tick', async (t) => {
  const h = harness(t);
  const entered = Promise.withResolvers();
  const pending = Promise.withResolvers();
  h.state.onProbe = async () => {
    entered.resolve();
    await pending.promise;
  };
  h.state.trajectories = [trajectory()];
  h.adapter.setAutoSwitch({ enabled: true });
  await entered.promise;
  h.adapter.close();
  pending.resolve();
  await yieldTurn();
  assert.deepEqual(h.state.attempts, []);
  assert.equal(h.config().lastEvent, null);
  assert.equal((await h.overview()).reasonCode, null);
});

test('turning OFF during staging aborts without restarting and discards the late switch', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory()];
  h.state.stageGate = Promise.withResolvers();
  h.adapter.setAutoSwitch({ enabled: true });
  const advancing = h.advance();
  for (let turn = 0; turn < 100 && !h.state.events.includes('staging:0'); turn++) await yieldTurn();
  assert.ok(h.state.events.includes('staging:0'));
  assert.equal(h.adapter.setAutoSwitch({ enabled: false }).autoSwitch.status, 'disabled');
  h.state.stageGate.resolve();
  await advancing;
  assert.deepEqual(h.state.events, ['credentials-written', 'staging:0', 'credentials-restored', 'abort']);
  assert.equal((await h.overview()).lastEvent, null);
  assert.equal(h.config().enabled, false);
});

test('manual switch preempts a staged automatic switch and records its own cooldown', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory()];
  h.state.stageGate = Promise.withResolvers();
  h.adapter.setAutoSwitch({ enabled: true });
  const advancing = h.advance();
  for (let turn = 0; turn < 100 && !h.state.events.includes('staging:0'); turn++) await yieldTurn();
  assert.ok(h.state.events.includes('staging:0'));
  const manual = h.adapter.switchAccount({ accountId: 'backup' });
  h.state.stageGate.resolve();
  await advancing;
  const result = await manual;
  assert.equal(result.result.status, 'restart_scheduled');
  assert.deepEqual(h.state.attempts.map(({ trigger }) => trigger), ['auto', 'manual']);
  assert.deepEqual(h.state.events, [
    'credentials-written', 'staging:0', 'credentials-restored', 'abort', 'credentials-written', 'staging:undefined'
  ]);
  assert.equal(h.config().cooldownUntilMs, h.state.now + 180_000);
  assert.equal(result.afterResponseFlushed(), true);
  assert.equal(h.state.events.filter((event) => event === 'go').length, 1);
});

test('instances sharing config observe disk cooldown and preserve another instance’s settings', async (t) => {
  const a = harness(t);
  a.state.trajectories = [trajectory()];
  a.adapter.setAutoSwitch({ enabled: true });
  await a.settle();
  const b = harness(t, { dataDir: a.dataDir });
  b.adapter.setAutoSwitch({ proactiveEarliestReset: true });
  const manual = await b.adapter.switchAccount({ accountId: 'backup' });
  assert.equal(manual.afterResponseFlushed(), true);

  await a.advance();
  const seen = await a.overview();
  assert.equal(seen.status, 'cooldown');
  assert.equal(seen.cooldownUntilMs, start + 180_000);
  assert.equal(seen.proactiveEarliestReset, true);
  assert.deepEqual(a.state.attempts, []);
  a.adapter.setAutoSwitch({ enabled: false });
  assert.equal((await b.overview()).enabled, false);
  assert.equal(b.adapter.setAutoSwitch({ proactiveEarliestReset: false }).autoSwitch.enabled, false);
  assert.equal(a.config().cooldownUntilMs, start + 180_000);
});

test('another instance turning OFF during worker staging vetoes restart before Viewer commits', async (t) => {
  const a = harness(t);
  a.state.trajectories = [trajectory()];
  a.state.stageGate = Promise.withResolvers();
  a.adapter.setAutoSwitch({ enabled: true });
  const advancing = a.advance();
  for (let turn = 0; turn < 100 && !a.state.events.includes('staging:0'); turn++) await yieldTurn();
  assert.ok(a.state.events.includes('staging:0'));
  const b = harness(t, { dataDir: a.dataDir });
  assert.equal(b.adapter.setAutoSwitch({ enabled: false }).autoSwitch.enabled, false);
  a.state.stageGate.resolve();
  await advancing;
  assert.deepEqual(a.state.events, ['credentials-written', 'staging:0', 'credentials-restored', 'abort']);
  assert.equal((await a.overview()).enabled, false);
  assert.equal(a.config().lastEvent, null);
});

test('a running instance reloads another instance’s handled event after cooldown expires', async (t) => {
  const a = harness(t);
  a.state.trajectories = [trajectory()];
  a.adapter.setAutoSwitch({ enabled: true });
  await a.settle();
  const b = harness(t, { dataDir: a.dataDir });
  b.state.trajectories = [trajectory()];
  await b.advance();
  assert.equal(b.state.events.at(-1), 'go');
  assert.deepEqual(b.config().handledEvents, [`${sensitive}:14`]);

  const when = b.config().cooldownUntilMs + 1;
  a.state.trajectories = [trajectory(undefined, { lastModifiedMs: when })];
  a.state.targetUpdated = when;
  await a.advance(when - a.state.now);
  await a.advance();
  assert.deepEqual(a.state.attempts, []);
});

test('failed config write keeps the last persisted toggle state and reports an error', async (t) => {
  const h = harness(t);
  h.adapter.setAutoSwitch({ enabled: true, proactiveEarliestReset: true });
  await h.settle();
  const lock = path.join(h.dataDir, 'switcher-config.lock');
  fs.writeFileSync(lock, '');
  const rejected = h.adapter.setAutoSwitch({ enabled: false, proactiveEarliestReset: false }).autoSwitch;
  assert.equal(rejected.status, 'error');
  assert.equal(rejected.reasonCode, 'auto_switch_persistence_failed');
  assert.equal(rejected.enabled, true);
  assert.equal(rejected.proactiveEarliestReset, true);
  assert.equal(h.config().enabled, true);
  assert.equal((await h.overview()).reasonCode, 'auto_switch_persistence_failed');

  fs.unlinkSync(lock);
  assert.equal(h.adapter.setAutoSwitch({ enabled: false }).autoSwitch.status, 'disabled');
  fs.writeFileSync(lock, '');
  const rejectedEnable = h.adapter.setAutoSwitch({ enabled: true }).autoSwitch;
  assert.equal(rejectedEnable.status, 'error');
  assert.equal(rejectedEnable.enabled, false);
});

test('a committed automatic switch sends go before saving even when bookkeeping fails', async (t) => {
  const h = harness(t);
  h.state.trajectories = [trajectory()];
  h.state.beforeManagerCommit = () => fs.writeFileSync(path.join(h.dataDir, 'switcher-config.lock'), '');
  h.state.beforeGo = () => assert.equal(h.config().lastEvent, null);
  h.adapter.setAutoSwitch({ enabled: true });
  await h.advance();
  assert.deepEqual(h.state.events, ['credentials-written', 'staging:0', 'go']);
  assert.equal(h.config().lastEvent, null);
  assert.equal((await h.overview()).status, 'error');
  assert.equal((await h.overview()).reasonCode, 'auto_switch_persistence_failed');
});
