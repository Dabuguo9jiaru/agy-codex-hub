'use strict';

const { createAutoSwitchStore, safeReason, projectLastEvent } = require('./auto-switch-store.cjs');
const { trajectoryActivity, detectQuotaBlock } = require('./quota-block-detector.cjs');

const GEMINI_POOL = 'shared_gemini_main';
const emailKey = (email) => typeof email === 'string' ? email.trim().toLowerCase() || null : null;
const resetPassed = (window, nowMs) => Number.isFinite(window.resetAtMs) && window.resetAtMs <= nowMs;
const futureReset = (window, nowMs) => Number.isFinite(window.resetAtMs) && window.resetAtMs > nowMs
  ? window.resetAtMs : null;
const geminiPool = (account) => account?.pools?.find((pool) => pool.poolKey === GEMINI_POOL);
const ineligible = (reasonCode, needsRefresh = false) => ({ eligible: false, reasonCode, needsRefresh });

function evaluateGeminiEligibility(account, nowMs) {
  const { weekly, fiveHour } = geminiPool(account) || {};
  if (!Number.isFinite(weekly?.remainingPct) || !Number.isFinite(fiveHour?.remainingPct)) {
    return ineligible('missing_gemini_quota');
  }
  if (weekly.remainingPct <= 0) {
    if (resetPassed(weekly, nowMs)) {
      return ineligible('weekly_reset_needs_refresh', true);
    }
    return ineligible('gemini_weekly_exhausted');
  }
  if (Number.isFinite(weekly.resetAtMs) && weekly.resetAtMs <= nowMs) {
    return ineligible('weekly_cycle_expired', true);
  }
  if (fiveHour.remainingPct <= 0 && !resetPassed(fiveHour, nowMs)) {
    return ineligible('gemini_five_hour_exhausted');
  }
  return { eligible: true, reasonCode: null, needsRefresh: false };
}

const rankingReasons = [
  'earliest_weekly_reset', 'earliest_five_hour_reset', 'highest_weekly_balance', 'highest_five_hour_balance'
];

function rankAutoSwitchCandidates(accounts, activeEmail, nowMs) {
  const eligible = accounts
    .filter((account) => account.switchable === true && !account.isActive && emailKey(account.email) !== emailKey(activeEmail)
      && evaluateGeminiEligibility(account, nowMs).eligible)
    .map((account) => {
      const { weekly, fiveHour } = geminiPool(account);
      const weeklyResetAtMs = futureReset(weekly, nowMs);
      const fiveHourResetAtMs = futureReset(fiveHour, nowMs);
      return {
        accountId: account.accountId, email: account.email, weeklyResetAtMs, fiveHourResetAtMs,
        scores: [weeklyResetAtMs ?? Infinity, fiveHourResetAtMs ?? Infinity, -weekly.remainingPct, -fiveHour.remainingPct]
      };
    });
  function differingScore(a, b) {
    return a.scores.findIndex((score, index) => score !== b.scores[index]);
  }
  eligible.sort((a, b) => {
    const index = differingScore(a, b);
    if (index !== -1) return a.scores[index] < b.scores[index] ? -1 : 1;
    return a.accountId < b.accountId ? -1 : Number(a.accountId > b.accountId);
  });
  return eligible.map(({ scores, ...candidate }, index) => {
    const other = eligible[index + 1] || eligible[index - 1];
    // The contract has no account-ID reason. For identical quota scores the
    // last balance criterion is displayed and accountId makes the order stable.
    const criterion = other ? differingScore(eligible[index], other) : -1;
    const selectionReason = other ? rankingReasons.at(criterion) : 'only_candidate';
    return { ...candidate, selectionReason };
  });
}

function hasExhaustedGeminiWindow(account, nowMs) {
  const pool = geminiPool(account);
  return [pool?.weekly, pool?.fiveHour].some((window) => Number.isFinite(window?.remainingPct)
    && window.remainingPct <= 0 && futureReset(window, nowMs) !== null);
}

function createAutoSwitchController({
  dataDir, nowFn = Date.now, pollIntervalMs = 5_000, failureWindowMs = 120_000,
  idleRequiredMs = 30_000, minEarlierMs = 12 * 3600 * 1000, maxCandidateAgeMs = 300_000,
  cooldownMs = 180_000, setTimeoutFn = setTimeout, clearTimeoutFn = clearTimeout,
  readOverview, probeTrajectories, readHostQuota, commitSwitch, isManualBusy = () => false,
  isCodexBusy = () => false
}) {
  const store = createAutoSwitchStore(dataDir || undefined);
  const initial = store.load();
  let config = initial.config;
  let readError = initial.readError;
  let writeError = false;
  let revision = 0;
  let closed = false;
  let timer;
  let poll;
  let pollAgain = false;
  let latestView;
  let previousEvent;
  let idleSince = null;
  let lastIdleSampleMs = null;
  let observedEmail = null;
  let expectedEmail = null;
  let status = 'watching';
  let reasonCode = null;

  function updateStatus(next, reason = null) {
    status = next;
    reasonCode = reason;
  }

  function adopt(next) {
    const modeChanged = config.enabled !== next.enabled || config.proactiveEarliestReset !== next.proactiveEarliestReset;
    const cooldownChanged = config.cooldownUntilMs !== next.cooldownUntilMs;
    const handledChanged = config.handledEvents.length !== next.handledEvents.length
      || config.handledEvents.some((key, index) => key !== next.handledEvents[index]);
    config = next;
    if (modeChanged || cooldownChanged || handledChanged) invalidate();
    if (modeChanged || cooldownChanged) updateStatus(config.cooldownUntilMs > nowFn() ? 'cooldown' : 'watching');
    if (!config.enabled) {
      cancelTimer();
      pollAgain = false;
    }
  }

  function sync() {
    const latest = store.load();
    readError = latest.readError;
    if (!readError) adopt(latest.config);
  }

  function save(change) {
    try {
      adopt(store.update(change));
      readError = false;
      writeError = false;
    } catch {
      writeError = true;
      sync();
    }
    return !writeError;
  }

  function resetIdle() {
    idleSince = null;
    lastIdleSampleMs = null;
  }

  function resetEvidence() {
    previousEvent = undefined;
    resetIdle();
  }

  function sampleIdle(nowMs) {
    if (idleSince === null || nowMs - lastIdleSampleMs > Math.max(pollIntervalMs * 2.5, 15_000)) {
      idleSince = nowMs;
    }
    lastIdleSampleMs = nowMs;
  }

  function state(view = latestView) {
    const nowMs = nowFn();
    const persistenceError = readError || writeError;
    const nextCandidate = view && rankAutoSwitchCandidates(view.accounts, view.active.email, nowMs)[0];
    return {
      enabled: config.enabled,
      proactiveEarliestReset: config.proactiveEarliestReset,
      status: persistenceError ? 'error' : config.enabled ? status : 'disabled',
      reasonCode: persistenceError ? 'auto_switch_persistence_failed' : config.enabled ? reasonCode : null,
      cooldownUntilMs: config.cooldownUntilMs,
      nextCandidate: nextCandidate || null,
      lastEvent: config.lastEvent
    };
  }

  function invalidate() {
    revision++;
    resetEvidence();
  }

  function recordCommit(targetEmail, eventKey, event) {
    resetEvidence();
    expectedEmail = emailKey(targetEmail);
    return save((latest) => ({
      ...latest,
      cooldownUntilMs: Math.max(latest.cooldownUntilMs ?? 0, nowFn() + cooldownMs),
      handledEvents: eventKey
        ? [...latest.handledEvents.filter((key) => key !== eventKey), eventKey].slice(-100) : latest.handledEvents,
      lastEvent: event ? projectLastEvent(event) : latest.lastEvent
    }));
  }

  function observeActive(view) {
    if (closed) return;
    if (view.active.source !== 'host_live') return;
    const email = emailKey(view.active.email);
    if (!email || email === observedEmail) return;
    const previous = observedEmail;
    observedEmail = email;
    const externalChange = previous && email !== expectedEmail;
    const matchesCommit = (event) => event?.outcome === 'restart_scheduled' && emailKey(event.targetEmail) === email;
    if (previous) resetEvidence();
    if (externalChange || matchesCommit(config.lastEvent)) {
      save((latest) => ({
        ...latest,
        cooldownUntilMs: externalChange
          ? Math.max(latest.cooldownUntilMs ?? 0, nowFn() + cooldownMs) : latest.cooldownUntilMs,
        lastEvent: matchesCommit(latest.lastEvent) ? { ...latest.lastEvent, outcome: 'verified' } : latest.lastEvent
      }));
    }
    if (previous || email === expectedEmail) expectedEmail = null;
  }

  function observeOverview(view) {
    if (closed) return;
    latestView = view;
    observeActive(view);
  }

  function isFresh(account, nowMs) {
    const capturedAt = account?.quotaUpdatedAtMs;
    return Number.isFinite(capturedAt) && capturedAt <= nowMs
      && (!Number.isFinite(maxCandidateAgeMs) || nowMs - capturedAt <= maxCandidateAgeMs);
  }

  function freshCandidate(view, nowMs) {
    return rankAutoSwitchCandidates(view.accounts.filter((account) => isFresh(account, nowMs)), view.active.email, nowMs)[0];
  }

  function activeAccount(view) {
    return view.accounts.find((account) => emailKey(account.email) === emailKey(view.active.email));
  }

  function qualifiesProactively(view, target, nowMs) {
    const active = activeAccount(view);
    if (!config.proactiveEarliestReset || !isFresh(active, nowMs)
      || !evaluateGeminiEligibility(active, nowMs).eligible) return false;
    const reset = futureReset(geminiPool(active).weekly, nowMs);
    return reset !== null && target.weeklyResetAtMs !== null && target.weeklyResetAtMs <= reset - minEarlierMs;
  }

  function canContinue(currentRevision) {
    return !closed && config.enabled && revision === currentRevision;
  }

  function inspect(view, trajectories, nowMs) {
    return detectQuotaBlock(trajectories, {
      nowMs, failureWindowMs,
      hostQuotaExhausted: async () => hasExhaustedGeminiWindow(await readHostQuota(view), nowFn())
    });
  }

  async function evaluate(currentRevision) {
    const isCurrent = () => canContinue(currentRevision);
    const usable = () => isCurrent() && !readError && !writeError && !isManualBusy();
    function canCommit() {
      sync();
      return usable() && !(config.cooldownUntilMs > nowFn());
    }
    if (!usable()) return;
    const view = await readOverview();
    if (!usable()) return;
    observeOverview(view);
    if (view.viewerAutoSwitchEnabled || view.switchPending || config.cooldownUntilMs > nowFn()) {
      resetEvidence();
      if (view.viewerAutoSwitchEnabled) updateStatus('watching', 'viewer_auto_switch_enabled');
      else if (view.switchPending && !(config.cooldownUntilMs > nowFn())) updateStatus('watching', 'restart_pending');
      else updateStatus('cooldown');
      return;
    }
    if (await isCodexBusy()) {
      resetEvidence();
      updateStatus('waiting_idle', 'deferred_codex_busy');
      return;
    }
    if (!usable()) return;
    if (view.active.source !== 'host_live') {
      resetEvidence();
      updateStatus('error', 'active_host_unavailable');
      return;
    }
    if (activeAccount(view)?.hasRefreshToken !== true) {
      resetEvidence();
      updateStatus('error', 'active_account_missing_credential');
      return;
    }
    const probeStartedMs = nowFn();
    const { trajectories } = await probeTrajectories({ nowMs: probeStartedMs, failureWindowMs });
    if (!canCommit()) return;
    const observation = await inspect(view, trajectories, nowFn());
    if (!canCommit()) return;
    const nowMs = nowFn();
    const eventKey = config.handledEvents.includes(observation.eventKey) ? null : observation.eventKey;
    const confirmed = eventKey && eventKey === previousEvent;
    previousEvent = eventKey;
    if (!observation.idleVerified) {
      resetIdle();
      updateStatus('waiting_idle', observation.anyRunning ? 'generation_in_progress' : 'idle_unverified');
      return;
    }
    sampleIdle(probeStartedMs);
    const candidate = freshCandidate(view, nowMs);
    if (!candidate) {
      const stale = rankAutoSwitchCandidates(view.accounts, view.active.email, nowMs).length > 0;
      updateStatus('blocked_no_candidates', stale ? 'candidate_quota_stale' : 'no_eligible_candidates');
      return;
    }
    const proactive = !eventKey && qualifiesProactively(view, candidate, nowMs);
    if (!confirmed && !(proactive && nowMs - idleSince >= idleRequiredMs)) {
      if (proactive) updateStatus('waiting_idle', 'idle_required');
      else updateStatus('watching', eventKey ? 'quota_block_unconfirmed' : null);
      return;
    }

    const trigger = confirmed ? 'quota_blocked' : 'proactive_earliest_reset';
    const sourceEmail = emailKey(view.active.email);
    const targetEmail = candidate.email;
    const event = (outcome, reason) => ({ trigger, atMs: nowFn(), targetEmail, outcome, reasonCode: reason });
    updateStatus('switching');
    const result = await commitSwitch({
      accountId: candidate.accountId, targetEmail, sourceEmail, canCommit,
      async check(readCurrent, probe, phase) {
        if (!canCommit()) return 'auto_switch_aborted';
        const identity = await probe({ nowMs: nowFn(), failureWindowMs, includeActive: true, identityOnly: true });
        if (!canCommit()) return 'auto_switch_aborted';
        if (emailKey(identity.activeEmail) !== sourceEmail) return 'source_account_changed';
        const current = await readCurrent();
        if (current.viewerAutoSwitchEnabled) return 'viewer_auto_switch_enabled';
        if (current.switchPending && phase === 'before_credential_write') return 'restart_pending';
        if (activeAccount(current)?.hasRefreshToken !== true) return 'active_account_missing_credential';
        if (confirmed && phase === 'before_credential_write') {
          const probeResult = await probe({ failureWindowMs, nowMs: nowFn() });
          const latest = await inspect(current, probeResult.trajectories, nowFn());
          if (!latest.idleVerified) {
            resetIdle();
            return latest.anyRunning ? 'generation_in_progress' : 'idle_unverified';
          }
          if (latest.eventKey !== eventKey) return 'quota_block_recovered';
        }
        if (!canCommit()) return 'auto_switch_aborted';
        const liveStartedMs = nowFn();
        const live = await probe({ failureWindowMs, nowMs: liveStartedMs, summariesOnly: true });
        if (!canCommit()) return 'auto_switch_aborted';
        const activity = trajectoryActivity(live.trajectories);
        if (!activity.idleVerified) {
          resetIdle();
          return activity.anyRunning ? 'generation_in_progress' : 'idle_unverified';
        }
        const now = nowFn();
        sampleIdle(liveStartedMs);
        const refreshed = freshCandidate(current, now);
        if (refreshed?.accountId !== candidate.accountId || emailKey(refreshed?.email) !== emailKey(targetEmail)
          || (proactive && !qualifiesProactively(current, refreshed, now))) return 'target_not_eligible';
        return proactive && now - idleSince < idleRequiredMs ? 'idle_required' : null;
      },
      onCommit() {
        return recordCommit(targetEmail, confirmed ? eventKey : null, event('restart_scheduled', null));
      }
    });
    sync();
    if (!isCurrent() || result.status === 'restart_scheduled') return;
    const reason = safeReason(result.reason, 'switch_failed');
    if (reason === 'auto_switch_aborted') return;
    if (reason === 'deferred_codex_busy') {
      resetEvidence();
      updateStatus('waiting_idle', reason);
      return;
    }
    const failed = result.status !== 'blocked';
    save((latest) => latest.enabled
      ? { ...latest, lastEvent: projectLastEvent(event(failed ? 'failed' : 'blocked', reason)) } : latest);
    if (['generation_in_progress', 'idle_unverified', 'idle_required'].includes(reason)) updateStatus('waiting_idle', reason);
    else if (reason === 'viewer_auto_switch_enabled' || reason === 'quota_block_recovered') updateStatus('watching', reason);
    else updateStatus('error', reason);
  }

  function cancelTimer() {
    if (timer !== undefined) clearTimeoutFn(timer);
    timer = undefined;
  }

  function start() {
    if (closed) return;
    sync();
    cancelTimer();
    if (!config.enabled) {
      timer = setTimeoutFn(start, pollIntervalMs);
      timer?.unref?.();
      return;
    }
    if (poll) {
      pollAgain = true;
      return poll;
    }
    const currentRevision = revision;
    poll = evaluate(currentRevision).catch(() => {
      if (canContinue(currentRevision)) {
        resetEvidence();
        updateStatus('error', 'language_server_unavailable');
      }
    }).finally(() => {
      poll = undefined;
      const immediate = pollAgain;
      pollAgain = false;
      if (closed) return;
      if (immediate && config.enabled) start();
      else {
        cancelTimer();
        timer = setTimeoutFn(start, pollIntervalMs);
        timer?.unref?.();
      }
    });
    return poll;
  }

  function configure(patch) {
    if (closed) return state();
    sync();
    const saved = save((latest) => ({
      ...latest,
      enabled: patch.enabled ?? latest.enabled,
      proactiveEarliestReset: patch.proactiveEarliestReset ?? latest.proactiveEarliestReset
    }));
    if (saved && config.enabled) start();
    return state();
  }

  function refreshConfig() {
    if (closed) return;
    sync();
    if (config.enabled && !poll && timer === undefined) start();
  }

  function close() {
    closed = true;
    invalidate();
    cancelTimer();
  }

  return { start, configure, state, observeOverview, refreshConfig, close, invalidate, recordCommit };
}

module.exports = { evaluateGeminiEligibility, rankAutoSwitchCandidates, createAutoSwitchController };
