'use strict';

const { randomUUID } = require('node:crypto');
const { closeSync, mkdirSync, openSync, readFileSync, renameSync, unlinkSync, writeFileSync } = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const triggers = new Set(['quota_blocked', 'proactive_earliest_reset']);
const outcomes = new Set(['restart_scheduled', 'verified', 'blocked', 'failed']);
const reasonCodes = new Set([
  'active_account_missing_credential', 'active_host_unavailable', 'viewer_auto_switch_enabled',
  'candidate_quota_stale', 'no_eligible_candidates', 'generation_in_progress', 'idle_required', 'idle_unverified',
  'quota_block_unconfirmed', 'quota_block_recovered', 'source_account_changed', 'target_not_eligible',
  'auto_switch_aborted', 'auto_switch_persistence_failed', 'concurrent_in_flight',
  'restart_pending', 'switch_lock_busy', 'desktop_executable_not_found', 'worker_stage_failed',
  'switch_failed', 'viewer_unavailable', 'language_server_unavailable', 'deferred_codex_busy'
]);

function safeReason(reason, fallback = null) {
  return reasonCodes.has(reason) ? reason : fallback;
}

function projectLastEvent(event) {
  if (!triggers.has(event?.trigger) || !outcomes.has(event.outcome) || !Number.isFinite(event.atMs)) return null;
  return {
    trigger: event.trigger,
    atMs: event.atMs,
    targetEmail: typeof event.targetEmail === 'string' && event.targetEmail.length <= 254
      && /^[\w.+%-]+@[\w.-]+\.[a-z\d-]{2,}$/i.test(event.targetEmail)
      ? event.targetEmail : null,
    outcome: event.outcome,
    reasonCode: safeReason(event.reasonCode)
  };
}

function switcherDataDir() {
  return process.env.AGY_REMOTE_SWITCHER_DATA
    || path.join(process.env.LOCALAPPDATA || os.homedir(), 'AGY Remote Switcher');
}

function createAutoSwitchStore(dataDir = switcherDataDir()) {
  const file = path.join(dataDir, 'switcher-config.json');
  const lock = path.join(dataDir, 'switcher-config.lock');

  function load() {
    let value;
    let readError = false;
    try {
      value = JSON.parse(readFileSync(file, 'utf8'));
    } catch (error) {
      readError = error.code !== 'ENOENT';
    }
    return {
      readError,
      config: {
        enabled: value?.enabled === true,
        proactiveEarliestReset: value?.proactiveEarliestReset === true,
        cooldownUntilMs: Number.isFinite(value?.cooldownUntilMs) ? value.cooldownUntilMs : null,
        handledEvents: Array.isArray(value?.handledEvents)
          ? [...new Set(value.handledEvents.filter((key) => typeof key === 'string'))].slice(-100) : [],
        lastEvent: projectLastEvent(value?.lastEvent)
      }
    };
  }

  function update(change) {
    const temporary = path.join(dataDir, `switcher-config.${randomUUID()}.tmp`);
    mkdirSync(dataDir, { recursive: true });
    // Keep the read/merge/rename together across stdio instances. Contention
    // fails the write without replacing another instance's config.
    const fd = openSync(lock, 'wx', 0o600);
    try {
      const { config, readError } = load();
      if (readError) throw new Error('Could not read switcher config.');
      const next = change(config);
      if (next !== config) {
        try {
          writeFileSync(temporary, JSON.stringify(next, null, 2) + '\n', { mode: 0o600, flag: 'wx' });
          renameSync(temporary, file);
        } catch (error) {
          try { unlinkSync(temporary); } catch {}
          throw error;
        }
      }
      return next;
    } finally {
      closeSync(fd);
      unlinkSync(lock);
    }
  }

  return { load, update };
}

module.exports = { createAutoSwitchStore, safeReason, projectLastEvent, switcherDataDir };
