'use strict';

const { randomUUID } = require('node:crypto');
const { mkdirSync, readFileSync, statSync, unlinkSync, writeFileSync } = require('node:fs');
const path = require('node:path');
const { resolveViewerDir, loadViewerModule } = require('./viewer-config.cjs');
const { stageRestartWorker } = require('./stage-restart.cjs');
const { createAutoSwitchController, rankAutoSwitchCandidates } = require('./auto-switch.cjs');
const { switcherDataDir } = require('./auto-switch-store.cjs');
const { probeLanguageServer } = require('./quota-block-detector.cjs');

const schemaVersion = require('./contracts/v1.json').schemaVersion;
const confirmationTtlMs = 120_000;
const sourceFields = [
  ['host_live', 'hostEmail'],
  ['os_credential', 'osEmail'],
  ['desktop_db', 'dbEmail'],
  ['cli', 'cliEmail']
];
const activeSources = new Set([...sourceFields.map(([source]) => source), 'store_cached']);
const poolLabels = [
  ['shared_gemini_main', 'Gemini'],
  ['shared_3p_pool', 'Claude / GPT']
];
const switchBlockReasons = new Set([
  'account_not_found', 'account_suspended', 'target_auth_invalid', 'missing_target_refresh_token',
  'concurrent_in_flight', 'restart_pending', 'generation_in_progress', 'switch_lock_busy', 'source_account_changed'
]);
const accountSwitchCodes = {
  suspended: 'account_suspended',
  auth_invalid: 'target_auth_invalid',
  missing_refresh_token: 'missing_target_refresh_token'
};

const asNumber = (value) => Number.isFinite(value) ? value : null;
const unsafeText = /(?:[\x00-\x1f\x7f/\\:=]|\b(?:oauth|access[_ -]?token|refresh[_ -]?token|bearer|token|secret|password|stack trace)\b|\bya29\.|\b1\/\/|[\w-]{40})/i;
const asString = (value) => typeof value === 'string' && value.length && value.length <= 120
  && !unsafeText.test(value) ? value : null;
const asEmail = (value) => typeof value === 'string' && value.length <= 254
  && /^[\w.+%-]+@[\w.-]+\.[a-z\d-]{2,}$/i.test(value) ? value : null;
const asAccountId = (value) => typeof value === 'string' && /^[a-z\d_.@+-]{1,256}$/i.test(value)
  && !/^(?:1\/\/|sk-|ya29\.|eyj)/i.test(value)
  && (value.length <= 64 || value.includes('@')) ? value : null;
const emailKey = (value) => asEmail(typeof value === 'string' ? value.trim() : value)?.toLowerCase() || null;

function projectActive(detected, state) {
  const detectedEmail = asEmail(detected?.email);
  const email = detectedEmail || asEmail(state.activeAccountEmail);
  if (!email) return { email: null, source: 'none' };
  const evidence = detectedEmail && sourceFields.find(([, field]) =>
    emailKey(detected.sources?.[field]) === emailKey(detectedEmail));
  const explicit = detectedEmail && activeSources.has(detected.source) ? detected.source : null;
  return { email, source: evidence?.[0] || explicit || 'store_cached' };
}

function projectWindow(bucket, nowMs) {
  if (!bucket) return null;
  const fraction = asNumber(bucket.remainingFraction);
  const pct = asNumber(bucket.remainingPct) ?? (fraction === null ? null : fraction * 100);
  const resetAtMs = asNumber(bucket.resetAtMs)
    ?? asNumber(Date.parse(bucket.resetTimeIso || bucket.resetTime || ''));
  return {
    remainingPct: pct === null ? null : Math.min(100, Math.max(0, pct)),
    resetAtMs,
    isResetPassed: bucket.isResetPassed === true || (resetAtMs !== null && resetAtMs <= nowMs)
  };
}

function findBucket(pool, ...keys) {
  const matches = (bucket) => keys.includes(bucket?.windowKey) || keys.includes(bucket?.windowShort);
  return pool.buckets?.find(matches)
    || (matches(pool.primaryBucket) ? pool.primaryBucket : null)
    || (matches(pool) ? pool : null);
}

function projectAccount(record, activeEmail, nowMs) {
  const email = asEmail(record.email);
  const accountId = asAccountId(record.accountId) || asAccountId(record.accountScopeKey);
  if (!email || !accountId) return null;
  const isActive = emailKey(email) === emailKey(activeEmail);
  let switchBlockReason = null;
  if (isActive) switchBlockReason = 'already_active';
  else if (record.suspended) switchBlockReason = 'suspended';
  else if (record.authInvalid) switchBlockReason = 'auth_invalid';
  else if (!(record.hasRefreshToken ?? Boolean(record.credential?.refreshToken))) {
    switchBlockReason = 'missing_refresh_token';
  }

  const pools = [];
  for (const [poolKey, label] of poolLabels) {
    const pool = record.quotaSnapshot?.pools?.find((candidate) => candidate?.poolKey === poolKey);
    if (!pool) continue;
    pools.push({
      poolKey,
      label,
      fiveHour: projectWindow(findBucket(pool, '5h'), nowMs),
      weekly: projectWindow(findBucket(pool, 'weekly', '7d'), nowMs)
    });
  }
  return {
    accountId,
    email,
    name: asString(record.name),
    tierLabel: asString(record.planLabel) || asString(record.tierName) || asString(record.tierId),
    isActive,
    switchable: switchBlockReason === null,
    switchBlockReason,
    quotaUpdatedAtMs: asNumber(record.lastQuotaUpdatedAtMs),
    pools
  };
}

function projectOffloadAdvice(active, accounts, nowMs, maxAgeMs) {
  const fresh = accounts.filter(({ quotaUpdatedAtMs }) => Number.isFinite(quotaUpdatedAtMs)
    && quotaUpdatedAtMs <= nowMs && (!Number.isFinite(maxAgeMs) || nowMs - quotaUpdatedAtMs <= maxAgeMs));
  const account = fresh.find((candidate) => candidate.isActive);
  const gemini = account?.pools.find(({ poolKey }) => poolKey === 'shared_gemini_main');
  const secondary = account?.pools.find(({ poolKey }) => poolKey === 'shared_3p_pool');
  const geminiFiveHourPct = gemini?.fiveHour?.remainingPct ?? null;
  const geminiWeeklyPct = gemini?.weekly?.remainingPct ?? null;
  const hasEligibleStandby = rankAutoSwitchCandidates(fresh, active.email, nowMs).length > 0;
  const usable = (window) => Number.isFinite(window?.remainingPct)
    && (window.remainingPct > 0 || window.isResetPassed);
  const secondaryPoolUsable = usable(secondary?.fiveHour) && usable(secondary?.weekly);
  let status = 'unknown';
  let recommendedStrategy = null;
  const knownBalances = [gemini?.fiveHour, gemini?.weekly]
    .filter((window) => Number.isFinite(window?.remainingPct) && !window.isResetPassed)
    .map((window) => window.remainingPct);
  if (knownBalances.length) {
    const lowest = Math.min(...knownBalances);
    if (lowest <= 15) {
      const exhausted = lowest <= 0;
      status = hasEligibleStandby ? 'standby_available' : exhausted ? 'exhausted_no_standby' : 'low_no_standby';
      if (!hasEligibleStandby) recommendedStrategy = 'codex_first';
    } else {
      status = 'healthy';
    }
  }
  return { status, geminiFiveHourPct, geminiWeeklyPct, hasEligibleStandby, secondaryPoolUsable, recommendedStrategy };
}

function rollbackStatus(rolledBack, attempted) {
  if (rolledBack === true) return 'reported_restored';
  return rolledBack === false || attempted ? 'unconfirmed' : 'not_needed';
}

function projectSwitchState(state) {
  const last = state.autoSwitchStatus?.lastResult;
  const targetEmail = asEmail(state.pendingRestartTargetEmail) || asEmail(last?.toEmail);
  if (state.pendingRestartTargetEmail || last?.restartPending) {
    return { status: 'restart_pending', targetEmail, rollback: 'not_needed', messageCode: null };
  }
  if (last?.ok === true && last.verifiedEffective === true) {
    return { status: 'verified', targetEmail, rollback: 'not_needed', messageCode: null };
  }
  if (last?.ok === false) {
    return {
      status: 'failed',
      targetEmail,
      rollback: rollbackStatus(last.rolledBack),
      messageCode: switchBlockReasons.has(last.reason) ? last.reason : 'switch_failed'
    };
  }
  return { status: 'idle', targetEmail: null, rollback: 'not_needed', messageCode: null };
}

function handoffUrl(email) {
  const url = new URL('https://accounts.google.com/AccountChooser');
  url.searchParams.set('Email', email);
  url.searchParams.set('continue', 'https://antigravity.google.com/');
  return url.href;
}

function refreshResult(accountId, status, reason = null, account = null, retryAtMs = null) {
  return { schemaVersion, accountId: account?.accountId === accountId ? accountId : '', status, reason, retryAtMs, account };
}

function switchResult(status, reason = null, fields = {}) {
  return {
    schemaVersion, status, reason, targetEmail: null, handoffUrl: null,
    confirmationId: null, rollback: 'not_needed', ...fields
  };
}

function createViewerAdapter(options = {}) {
  const nowFn = options.nowFn ?? Date.now;
  const isExecutableFile = options.isExecutableFile ?? options.existsSync ?? ((file) => statSync(file).isFile());
  const stageWorker = options.stageRestartWorker ?? stageRestartWorker;
  const isCodexBusy = options.isCodexBusy ?? (() => false);
  const reserveCodexRestart = options.reserveCodexRestart ?? (async () => (
    await isCodexBusy() ? null : { isValid: () => true, release() {} }
  ));
  const stateDir = options.stateDir ?? process.env.AG_METER_STATE_DIR;
  // The Viewer keeps plugin settings separate from the default account state directory.
  const settingsDir = options.managerOptions?.agDir || options.managerOptions?.targetDir
    || (options.stateDir !== process.env.AG_METER_STATE_DIR ? options.stateDir : undefined);
  const confirmations = new Map();
  let viewer;
  let queue = Promise.resolve();
  let switchInFlight = false;
  let manualInFlight = false;
  let automaticInFlight = false;
  let stagedWorker;
  let restartPendingFlush = false;
  let abortPendingRestart;
  let restoredSwitch;
  let closed = false;
  const dataDir = options.autoSwitchOptions?.dataDir || options.dataDir || switcherDataDir();
  const unreleasedFile = path.join(dataDir, 'unreleased-manual-restart.json');
  let unreleased;
  try {
    const saved = JSON.parse(readFileSync(unreleasedFile, 'utf8'));
    unreleased = { targetEmail: asEmail(saved?.targetEmail), fromEmail: emailKey(saved?.fromEmail), atMs: asNumber(saved?.atMs) };
  } catch (error) {
    if (error?.code !== 'ENOENT') unreleased = { targetEmail: null };
  }

  function reportRestartIssue(message) {
    // Once the manager returns success it no longer exposes the credential
    // snapshot. Its pending-switch recovery owns any eventual rollback.
    try {
      options.onRestartIssue?.(`AGY Account Switcher: ${message} Credential rollback is unconfirmed.`);
    } catch {
      // A diagnostic sink cannot change the result of the switch.
    }
  }

  function markUnreleased(targetEmail, fromEmail, atMs) {
    const record = { targetEmail, fromEmail, atMs };
    mkdirSync(dataDir, { recursive: true });
    writeFileSync(unreleasedFile, JSON.stringify(record), { flag: 'wx', mode: 0o600 });
    unreleased = record;
    restoredSwitch = undefined;
  }

  function clearUnreleased() {
    try {
      unlinkSync(unreleasedFile);
    } catch (error) {
      if (error?.code !== 'ENOENT') return false;
    }
    unreleased = undefined;
    return true;
  }

  function abortedSwitchState(rollback = 'unconfirmed') {
    return { status: 'failed', targetEmail: unreleased.targetEmail, rollback, messageCode: 'switch_aborted' };
  }

  function currentSwitchState(state, active, detected) {
    if (!unreleased) return restoredSwitch ?? projectSwitchState(state);
    if (restartPendingFlush) {
      return { status: 'restart_pending', targetEmail: unreleased.targetEmail, rollback: 'not_needed', messageCode: null };
    }
    const failed = abortedSwitchState();
    const last = state.autoSwitchStatus?.lastResult;
    const target = emailKey(unreleased.targetEmail);
    const matchingResult = target && emailKey(last?.toEmail) === target && last.atMs === unreleased.atMs;
    if (!matchingResult || last.restartPending || state.pendingRestartTargetEmail || active.source !== 'host_live') {
      return failed;
    }
    const live = emailKey(active.email);
    const diskEmails = [detected?.sources?.osEmail, detected?.sources?.dbEmail].map(emailKey).filter(Boolean);
    const targetEmail = unreleased.targetEmail;
    if (last.ok === true && last.verifiedEffective === true && live === target && clearUnreleased()) {
      return projectSwitchState(state);
    }
    if (live === target && diskEmails.length && diskEmails.every((email) => email === target) && clearUnreleased()) {
      return { status: 'verified', targetEmail, rollback: 'not_needed', messageCode: null };
    }
    const source = unreleased.fromEmail;
    // Viewer can report rolledBack based on the host alone, which may still be
    // using its old in-memory session while the target credentials are on disk.
    if (last.ok === false && last.rolledBack === true && source && live === source
      && diskEmails.length && diskEmails.every((email) => email === source)) {
      const restored = abortedSwitchState('reported_restored');
      if (clearUnreleased()) {
        restoredSwitch = restored;
        return restored;
      }
    }
    return failed;
  }

  function serialize(operation) {
    const task = queue.then(operation);
    queue = task.catch(() => {});
    return task;
  }

  function getViewer() {
    if (viewer) return viewer;
    const modules = options.viewerModules;
    const viewerDir = resolveViewerDir(options.viewerDir, { viewerModules: modules });
    const accounts = loadViewerModule(viewerDir, 'meter-accounts.js',
      ['getSharedAccountsManager'], modules?.accounts);
    const collector = loadViewerModule(viewerDir, 'meter-collector.js',
      ['fetchQuotaSnapshotFromHost', 'getPluginSettings'], modules?.collector);
    const launcher = loadViewerModule(viewerDir, 'launcher-config.js',
      ['resolveDesktopExecutable', 'relaunchDesktopHost'], modules?.launcher);
    const mgr = accounts.getSharedAccountsManager({
      ...(stateDir ? { stateDir } : {}),
      allowDaemonFallback: true,
      allowHostOriginFallback: true,
      ...options.managerOptions
    });
    viewer = { viewerDir, mgr, collector, launcher };
    return viewer;
  }

  async function readState(mgr) {
    const detected = await mgr.detectCurrentActiveAccount();
    const state = await mgr.getOverviewState();
    const active = projectActive(detected, state);
    return { state, active, accountScopeKey: detected?.accountScopeKey, switchState: currentSwitchState(state, active, detected) };
  }

  function projectAccounts(state, email, includeCredential = false) {
    const nowMs = nowFn();
    return (state.accounts || []).filter(Boolean).map((record) => {
      const account = projectAccount(record, email, nowMs);
      return account && (includeCredential ? { ...account, hasRefreshToken: record.hasRefreshToken === true } : account);
    }).filter(Boolean);
  }

  function automationView(state, active, accountScopeKey) {
    return {
      active,
      accounts: projectAccounts(state, active.email, true),
      accountScopeKey: asString(accountScopeKey) || asString(state.activeAccountScopeKey),
      viewerAutoSwitchEnabled: state.autoSwitch?.enabled === true,
      switchPending: Boolean(unreleased) || projectSwitchState(state).status === 'restart_pending'
    };
  }

  async function probeTrajectories(args) {
    const { viewerDir } = getViewer();
    if (args.identityOnly && options.probeActiveAccount) {
      return { activeEmail: await options.probeActiveAccount({ viewerDir }) };
    }
    if (!options.probeTrajectories) {
      return probeLanguageServer({ viewerDir, localApi: options.viewerModules?.localApi, ...args });
    }
    const result = await options.probeTrajectories({ viewerDir, ...args });
    return Array.isArray(result) ? { trajectories: result } : result;
  }

  async function readHostQuota(view) {
    const active = view.accounts.find((account) => account.isActive);
    const expectedAccountScopeKey = view.accountScopeKey || active?.accountId;
    if (!expectedAccountScopeKey) return null;
    const { collector } = getViewer();
    const outcome = await collector.fetchQuotaSnapshotFromHost({
      allowDaemonFallback: true,
      allowHostOriginFallback: true,
      ...(settingsDir ? { stateDir: settingsDir } : {}),
      ...options.hostSnapshotOptions,
      force: true,
      source: 'auto_switch_quota_block',
      expectedAccountScopeKey
    });
    if (outcome?.ok !== true || outcome.identityVerified === false || outcome.accountIdentityMismatch
      || outcome.cacheHit || outcome.staleDiscarded
      || (outcome.accountScopeKey && outcome.accountScopeKey !== expectedAccountScopeKey)
      || (outcome.email && emailKey(outcome.email) !== emailKey(view.active.email))) return null;
    return projectAccount({
      accountId: expectedAccountScopeKey, email: view.active.email, quotaSnapshot: outcome.snapshot
    }, view.active.email, nowFn());
  }

  const autoSwitch = createAutoSwitchController({
    ...options, ...options.autoSwitchOptions, nowFn,
    readOverview: () => serialize(async () => {
      const { state, active, accountScopeKey } = await readState(getViewer().mgr);
      return automationView(state, active, accountScopeKey);
    }),
    probeTrajectories,
    readHostQuota,
    commitSwitch: (automatic) => serialize(async () => {
      if (switchInFlight || !automatic.canCommit()) return switchResult('blocked', 'auto_switch_aborted');
      automaticInFlight = true;
      switchInFlight = true;
      try {
        return await performSwitch(automatic, automatic);
      } finally {
        automaticInFlight = false;
      }
    }),
    isManualBusy: () => manualInFlight || restartPendingFlush,
    isCodexBusy
  });

  function findAccount(state, active, accountId) {
    const record = state.accounts?.find((item) => (item?.accountId || item?.accountScopeKey) === accountId);
    return record ? projectAccount(record, active.email, nowFn()) : null;
  }

  function directQueryEnabled(collector) {
    return collector.getPluginSettings(settingsDir ? { stateDir: settingsDir } : undefined)?.directBackupAccountQuotaQueryEnabled === true;
  }

  function unavailableOverview(viewerError) {
    return {
      schemaVersion, viewerAvailable: false, viewerError, directBackupQueryEnabled: false,
      active: { email: null, source: 'none' }, accounts: [],
      offloadAdvice: projectOffloadAdvice({ email: null }, [], nowFn(), 300_000),
      switchState: unreleased && !restartPendingFlush ? abortedSwitchState() : projectSwitchState({})
    };
  }

  function getOverview(args = {}) {
    autoSwitch.refreshConfig();
    const includeAutoSwitch = args.includeAutoSwitch === true;
    const autoFields = (active, accounts) => includeAutoSwitch
      ? { autoSwitch: autoSwitch.state({ active, accounts }) } : {};
    return serialize(async () => {
      let loaded;
      try {
        loaded = getViewer();
      } catch (error) {
        return {
          ...unavailableOverview(error?.code === 'viewer_not_found' ? 'viewer_not_found' : 'viewer_invalid'),
          ...autoFields({ email: null }, [])
        };
      }
      try {
        const { state, active, switchState } = await readState(loaded.mgr);
        const accounts = projectAccounts(state, active.email);
        autoSwitch.refreshConfig();
        autoSwitch.observeOverview({ active, accounts });
        return {
          schemaVersion,
          viewerAvailable: true,
          viewerError: null,
          directBackupQueryEnabled: directQueryEnabled(loaded.collector),
          active,
          accounts,
          switchState,
          offloadAdvice: projectOffloadAdvice(active, accounts, nowFn(),
            options.autoSwitchOptions?.maxCandidateAgeMs ?? options.maxCandidateAgeMs ?? 300_000),
          ...autoFields(active, accounts)
        };
      } catch {
        return {
          ...unavailableOverview('viewer_invalid'),
          ...autoFields({ email: null }, [])
        };
      }
    });
  }

  function refreshQuota({ accountId }) {
    return serialize(async () => {
      let loaded;
      try {
        loaded = getViewer();
      } catch {
        return refreshResult(accountId, 'failed', 'viewer_unavailable');
      }
      const { mgr, collector } = loaded;
      let account = null;
      try {
        const { state, active } = await readState(mgr);
        account = findAccount(state, active, accountId);
        if (!account) return refreshResult(accountId, 'failed', 'account_not_found');

        const outcome = await mgr.refreshAccountQuota(account.email, {
          manual: true,
          fetchActiveHostSnapshot: ({ force, manual, accountScopeKey }) => collector.fetchQuotaSnapshotFromHost({
            force: Boolean(force),
            manual: manual !== false,
            source: manual !== false ? 'manual_account_refresh' : 'auto_poll',
            allowDaemonFallback: true,
            allowHostOriginFallback: true,
            ...(settingsDir ? { stateDir: settingsDir } : {}),
            ...(accountScopeKey ? { expectedAccountScopeKey: accountScopeKey } : {}),
            ...options.hostSnapshotOptions
          })
        });
        const updated = outcome?.account && projectAccount(outcome.account, active.email, nowFn());
        if (updated?.accountId === accountId) account = updated;
        else if (outcome?.ok || ['updated', 'unchanged'].includes(outcome?.status)) {
          account = findAccount(await mgr.getOverviewState(), active, accountId) || account;
        }

        if (outcome?.backoffActive || outcome?.status === 'backoff' || Number(outcome?.httpStatus ?? outcome?.status) === 429) {
          const retryAfterMs = asNumber(outcome.retryAfterMs);
          const retryAtMs = asNumber(outcome.retryAtMs) ?? (retryAfterMs === null ? null : nowFn() + retryAfterMs);
          return refreshResult(accountId, 'backoff', 'rate_limited_429', account, retryAtMs);
        }
        if (outcome?.blockedByPolicy || outcome?.reason === 'direct_query_disabled') {
          return refreshResult(accountId, 'blocked', 'direct_query_disabled', account);
        }
        if (outcome?.suspended || outcome?.status === 'suspended') return refreshResult(accountId, 'blocked', 'account_suspended', account);
        if (outcome?.status === 'blocked') return refreshResult(accountId, 'blocked', 'refresh_blocked', account);
        if (outcome?.staleDiscarded || outcome?.status === 'stale_discarded') {
          return refreshResult(accountId, 'skipped', 'stale_discarded', account);
        }
        if (outcome?.skipped || outcome?.status === 'skipped') return refreshResult(accountId, 'skipped', null, account);
        if (outcome?.unchanged || outcome?.status === 'unchanged') return refreshResult(accountId, 'unchanged', null, account);
        if (outcome?.ok || outcome?.status === 'updated') return refreshResult(accountId, 'updated', null, account);
        return refreshResult(accountId, 'failed', outcome?.authInvalid ? 'auth_invalid' : 'refresh_failed', account);
      } catch {
        return refreshResult(accountId, 'failed', 'refresh_failed', account);
      }
    });
  }

  async function performSwitch({ accountId, confirmationId }, automatic) {
    let releaseSwitch = true;
    let targetEmail = null;
    let attempted = false;
    let stagingFailed = false;
    let autoBlockReason = null;
    let restartReservation;
    try {
      if (closed) return switchResult('failed', 'switch_aborted');
      let loaded;
      try {
        loaded = getViewer();
      } catch {
        return switchResult('failed', 'viewer_unavailable');
      }
      const { mgr, launcher, viewerDir } = loaded;
      const { state, active } = await readState(mgr);
      if (unreleased) {
        return switchResult('blocked', 'switch_aborted', { targetEmail: unreleased.targetEmail, rollback: 'unconfirmed' });
      }
      restoredSwitch = undefined;
      const sourceEmail = emailKey(active.email);
      if (automatic && (!automatic.canCommit() || sourceEmail !== automatic.sourceEmail || active.source !== 'host_live')) {
        return switchResult('blocked', automatic.canCommit() ? 'source_account_changed' : 'auto_switch_aborted');
      }
      const nowMs = nowFn();
      const confirmation = confirmations.get(confirmationId);
      for (const [id, pending] of confirmations) {
        if (pending.expiresAtMs <= nowMs) confirmations.delete(id);
      }
      if (confirmationId !== undefined) {
        if (!confirmation || confirmation.expiresAtMs <= nowMs
          || confirmation.sourceEmail !== sourceEmail || confirmation.targetAccountId !== accountId) {
          return switchResult('blocked', 'invalid_confirmation_id');
        }
        confirmations.delete(confirmationId);
      }

      const account = findAccount(state, active, accountId);
      if (!account) return switchResult('blocked', 'account_not_found');
      targetEmail = account.email;
      if (automatic && emailKey(targetEmail) !== emailKey(automatic.targetEmail)) {
        return switchResult('blocked', 'target_not_eligible', { targetEmail });
      }
      if (account.isActive) {
        return switchResult('already_active', 'already_active', { targetEmail, handoffUrl: handoffUrl(targetEmail) });
      }
      if (!account.switchable) return switchResult('blocked', accountSwitchCodes[account.switchBlockReason], { targetEmail });
      let usableExecutable = false;
      try {
        const executable = await launcher.resolveDesktopExecutable();
        usableExecutable = Boolean(executable && isExecutableFile(executable));
      } catch {
        // The manager must not begin a credential switch without a usable launcher.
      }
      if (!usableExecutable) {
        return switchResult('blocked', 'desktop_executable_not_found', { targetEmail });
      }
      if (closed) return switchResult('failed', 'switch_aborted', { targetEmail });

      async function checkAutomatic(phase, preActiveEmail = sourceEmail) {
        if (!automatic.canCommit()) return 'auto_switch_aborted';
        if (emailKey(preActiveEmail) !== sourceEmail) return 'source_account_changed';
        try {
          if (await isCodexBusy()) return 'deferred_codex_busy';
          const reason = await automatic.check(async () => automationView(
            await mgr.getOverviewState(), { email: sourceEmail, source: 'host_live' }
          ), probeTrajectories, phase);
          if (reason) return reason;
          if (phase === 'before_restart') {
            if (!restartReservation?.isValid()) {
              restartReservation?.release();
              restartReservation = await reserveCodexRestart();
            }
            if (!restartReservation?.isValid()) return 'deferred_codex_busy';
          } else if (await isCodexBusy()) {
            return 'deferred_codex_busy';
          }
          return automatic.canCommit() ? null : 'auto_switch_aborted';
        } catch {
          return 'language_server_unavailable';
        }
      }

      attempted = true;
      const switchAtMs = nowFn();
      const outcome = await mgr.switchActiveAccount(targetEmail, {
        trigger: automatic ? 'auto' : 'manual',
        ...(!automatic && { nowMs: switchAtMs }),
        warnIfActiveUnrecoverable: true,
        confirmSwitchWithoutBackup: confirmationId !== undefined,
        ...(automatic ? {
          async preCommitCheck({ phase, preActiveEmail }) {
            autoBlockReason = await checkAutomatic(phase, preActiveEmail);
            return autoBlockReason
              ? { ok: false, reason: autoBlockReason, error: 'Automatic switch conditions changed.' }
              : { ok: true };
          }
        } : confirmation ? {
          async preCommitCheck({ phase, preActiveEmail }) {
            if (phase === 'before_credential_write') {
              const recordedEmail = emailKey(preActiveEmail);
              if (recordedEmail !== confirmation.sourceEmail) {
                return { ok: false, reason: 'source_account_changed', error: 'The source account changed. Confirm a new switch.' };
              }
              try {
                const fresh = await mgr.detectCurrentActiveAccount();
                const liveEmail = emailKey(fresh?.email);
                if (liveEmail && liveEmail !== confirmation.sourceEmail) {
                  return { ok: false, reason: 'source_account_changed', error: 'The source account changed. Confirm a new switch.' };
                }
              } catch {
                // Fall back to recordedEmail if live detection throws.
              }
            }
            return { ok: true };
          }
        } : {}),
        restartClient: async () => {
          try {
            if (closed) throw new Error();
            if (automatic && !automatic.canCommit()) {
              autoBlockReason = 'auto_switch_aborted';
              return { supported: true, ok: false, error: 'Automatic switch was aborted.' };
            }
            stagedWorker = await stageWorker({
              viewerDir, stateDir, readyTimeoutMs: options.workerReadyTimeoutMs, delayMs: automatic ? 0 : options.restartDelayMs
            });
            if (automatic) {
              autoBlockReason = await checkAutomatic('before_restart');
              if (autoBlockReason) return { supported: true, ok: false, error: 'Automatic switch conditions changed.' };
            }
            if (closed || !stagedWorker?.isAlive?.()
              || typeof stagedWorker.sendGo !== 'function' || typeof stagedWorker.abort !== 'function') {
              throw new Error();
            }
            // Keep the handoff record before returning success to Viewer.
            // After this callback returns, its transaction may discard the snapshot.
            if (!automatic) markUnreleased(targetEmail, sourceEmail, switchAtMs);
            return { supported: true, ok: true };
          } catch {
            stagingFailed = true;
            return { supported: true, ok: false, error: 'Restart worker could not be staged.' };
          }
        }
      });

      if (automatic && outcome?.requiresConfirm) {
        return switchResult('blocked', 'active_account_missing_credential', { targetEmail });
      }
      if (outcome?.requiresConfirm && outcome.reason === 'active_account_missing_credential') {
        const id = randomUUID();
        confirmations.set(id, {
          sourceEmail: emailKey(outcome.fromEmail) || sourceEmail,
          targetAccountId: accountId,
          expiresAtMs: nowFn() + confirmationTtlMs
        });
        return switchResult('confirmation_required', 'active_account_missing_credential', {
          targetEmail, confirmationId: id
        });
      }
      if (outcome?.ok === true && outcome.restartPending === true) {
        if (!automatic) autoSwitch.recordCommit(targetEmail);
        if ((!automatic && closed) || stagingFailed || autoBlockReason || !stagedWorker?.isAlive?.()) {
          if (automatic) autoSwitch.recordCommit(targetEmail);
          reportRestartIssue(closed
            ? 'Transport closed before the pending switch response could be flushed.'
            : 'The staged restart worker exited before the switch could be reported.');
          return switchResult('failed', closed ? 'switch_aborted' : 'worker_stage_failed', {
            targetEmail, rollback: 'unconfirmed'
          });
        }
        const result = switchResult('restart_scheduled', null, { targetEmail, handoffUrl: handoffUrl(targetEmail) });
        const worker = stagedWorker;
        const onWriteError = () => reportRestartIssue('The restart command could not be delivered to the worker.');
        if (automatic) {
          const reservation = restartReservation;
          if (!reservation?.isValid()) {
            autoSwitch.recordCommit(targetEmail);
            reportRestartIssue('The Codex restart reservation expired before the restart command was sent.');
            return switchResult('failed', 'worker_stage_failed', { targetEmail, rollback: 'unconfirmed' });
          }
          if (!worker.sendGo(() => {
            reservation.release();
            onWriteError();
          }, () => reservation.release())) {
            autoSwitch.recordCommit(targetEmail);
            reportRestartIssue('The staged worker was unavailable after the automatic switch committed.');
            return switchResult('failed', 'worker_stage_failed', { targetEmail, rollback: 'unconfirmed' });
          }
          restartReservation = undefined;
          stagedWorker = undefined;
          // Viewer has already committed credentials. Release the restart
          // before doing any bookkeeping that could fail.
          automatic.onCommit();
          return result;
        }
        releaseSwitch = false;
        restartPendingFlush = true;
        function finishManualHandoff() {
          stagedWorker = undefined;
          restartPendingFlush = false;
          switchInFlight = false;
        }
        function abortManualHandoff(message) {
          worker.abort();
          finishManualHandoff();
          reportRestartIssue(message);
        }
        abortPendingRestart = (message) => {
          abortPendingRestart = undefined;
          abortManualHandoff(message);
        };
        return {
          result,
          abortRestart() {
            if (stagedWorker !== worker || !abortPendingRestart) return false;
            abortPendingRestart('The staged restart was aborted before release.');
            return true;
          },
          afterResponseFlushed() {
            if (stagedWorker !== worker || !abortPendingRestart) return false;
            abortPendingRestart = undefined;
            stagedWorker = undefined;
            if (worker.isAlive() && worker.sendGo(
              () => abortManualHandoff('The restart command could not be delivered to the worker.'),
              () => {
                clearUnreleased();
                finishManualHandoff();
              }
            )) return true;
            abortManualHandoff('The staged restart worker was unavailable when the switch response flushed.');
            return false;
          }
        };
      }

      if (!automatic && unreleased && outcome?.rolledBack === true) {
        const restored = abortedSwitchState('reported_restored');
        if (clearUnreleased() && closed) restoredSwitch = restored;
      }
      const blockReason = autoBlockReason || (switchBlockReasons.has(outcome?.reason) ? outcome.reason : null);
      return switchResult(blockReason ? 'blocked' : 'failed',
        blockReason || (stagingFailed ? 'worker_stage_failed' : 'switch_failed'), {
          targetEmail,
          rollback: rollbackStatus(outcome?.rolledBack, !blockReason && !outcome?.abortedBeforeWrite)
        });
    } catch {
      return switchResult('failed', stagingFailed ? 'worker_stage_failed' : 'switch_failed', {
        targetEmail, rollback: rollbackStatus(undefined, attempted)
      });
    } finally {
      restartReservation?.release();
      if (releaseSwitch) {
        stagedWorker?.abort?.();
        stagedWorker = undefined;
        switchInFlight = false;
      }
    }
  }

  function switchAccount(args) {
    if (manualInFlight || (switchInFlight && !automaticInFlight)) {
      return Promise.resolve(switchResult('blocked', 'concurrent_in_flight'));
    }
    manualInFlight = true;
    autoSwitch.invalidate();
    return serialize(() => {
      switchInFlight = true;
      return performSwitch(args);
    }).finally(() => { manualInFlight = false; });
  }

  function setAutoSwitch(args) {
    return { schemaVersion, autoSwitch: autoSwitch.configure(args) };
  }

  function close() {
    closed = true;
    autoSwitch.close();
    confirmations.clear();
    abortPendingRestart?.('Transport closed before the pending switch response could be flushed.');
    if (!automaticInFlight) {
      stagedWorker?.abort?.();
      stagedWorker = undefined;
    }
  }

  autoSwitch.start();
  return { getOverview, refreshQuota, switchAccount, setAutoSwitch, close };
}

module.exports = { createViewerAdapter };
