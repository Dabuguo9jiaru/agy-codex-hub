'use strict';

const { Console } = require('node:console');
const { randomUUID } = require('node:crypto');
const { createInterface } = require('node:readline');
const { tools } = require('./contracts/v1.json');
const { createViewerAdapter } = require('./viewer-adapter.cjs');

function validArgs(schema, args) {
  if (!args || typeof args !== 'object' || Array.isArray(args)) return false;
  const fields = Object.entries(args);
  return fields.length >= (schema.minProperties ?? 0)
    && (schema.required ?? []).every((name) => Object.hasOwn(args, name))
    && fields.every(([name, value]) => {
      if (!Object.hasOwn(schema.properties, name)) return false;
      const spec = schema.properties[name];
      return typeof value === spec.type
        && (spec.type !== 'string' || ([...value].length >= spec.minLength && [...value].length <= spec.maxLength));
    });
}

function runBridge({ input = process.stdin, output = process.stdout, generation,
  createAdapter = createViewerAdapter, releaseTimeoutMs = 30_000 } = {}) {
  const reader = createInterface({ input, crlfDelay: Infinity });
  const releases = new Map();
  const busyChecks = new Map();
  const restartReservations = new Set();
  let stopped = false;
  const adapter = createAdapter({ isCodexBusy, reserveCodexRestart });

  function write(fields) {
    if (!stopped) output.write(JSON.stringify({ ...fields, generation }) + '\n', (error) => {
      if (error) stop();
    });
  }

  function isCodexBusy() {
    return queryCodexBusy(randomUUID());
  }

  function queryCodexBusy(checkId, reserve = false) {
    if (stopped) return Promise.resolve(true);
    return new Promise((resolve) => {
      function finish(busy) {
        clearTimeout(timer);
        busyChecks.delete(checkId);
        resolve(busy);
      }
      const timer = setTimeout(() => finish(true), 1500);
      busyChecks.set(checkId, finish);
      write({ method: 'codex_busy_query', checkId, ...(reserve && { reserve: true }) });
    });
  }

  function releaseCodexRestart(checkId) {
    if (restartReservations.delete(checkId)) write({ method: 'codex_restart_release', checkId });
  }

  async function reserveCodexRestart() {
    if (stopped) return null;
    const checkId = randomUUID();
    // Measure from before the request so the local lease cannot outlive Python's 15s reservation.
    const expiresAt = performance.now() + 15_000;
    restartReservations.add(checkId);
    const busy = await queryCodexBusy(checkId, true);
    if (busy || stopped) {
      releaseCodexRestart(checkId);
      return null;
    }
    return {
      isValid: () => !stopped && restartReservations.has(checkId) && performance.now() < expiresAt,
      release: () => releaseCodexRestart(checkId)
    };
  }

  function finishRelease(releaseId, go) {
    const pending = releases.get(releaseId);
    if (!pending) return false;
    releases.delete(releaseId);
    clearTimeout(pending.timer);
    return go ? pending.release() === true : pending.abort() === true;
  }

  function stop() {
    if (stopped) return;
    for (const checkId of restartReservations) releaseCodexRestart(checkId);
    stopped = true;
    for (const releaseId of releases.keys()) finishRelease(releaseId, false);
    for (const finish of busyChecks.values()) finish(true);
    adapter.close();
    reader.close();
    input.destroy();
  }

  async function dispatch(method, args) {
    if (method === 'release_restart' || method === 'abort_restart') {
      return { accepted: finishRelease(args?.releaseId, method === 'release_restart') };
    }
    if (!Object.hasOwn(tools, method) || method === 'open_switcher' || !validArgs(tools[method].inputSchema, args)) {
      return { error: 'invalid_request' };
    }
    switch (method) {
      case 'get_overview': return { result: await adapter.getOverview(args) };
      case 'refresh_quota': return { result: await adapter.refreshQuota(args) };
      case 'set_auto_switch': return { result: await adapter.setAutoSwitch(args) };
      case 'switch_account': {
        const outcome = await adapter.switchAccount(args);
        if (!outcome.afterResponseFlushed) return { result: outcome };
        if (stopped) {
          outcome.abortRestart();
          return {};
        }
        const releaseId = randomUUID();
        const timer = setTimeout(() => finishRelease(releaseId, false), releaseTimeoutMs);
        releases.set(releaseId, { timer, release: outcome.afterResponseFlushed, abort: outcome.abortRestart });
        return { result: outcome.result, releaseId };
      }
    }
  }

  async function handleLine(line) {
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      return;
    }
    if (stopped || !message) return;
    if (message.method === 'codex_busy_state') {
      if (message.generation === generation && typeof message.codexBusy === 'boolean') {
        busyChecks.get(message.checkId)?.(message.codexBusy);
      }
      return;
    }
    const { id, method, params } = message;
    if (!Number.isSafeInteger(id)) return;
    if (message.generation !== generation) {
      write({ id, error: 'invalid_generation' });
      return;
    }
    try {
      write({ id, ...await dispatch(method, params) });
    } catch {
      write({ id, error: 'bridge_unavailable' });
    }
  }

  reader.on('line', (line) => { void handleLine(line).catch(stop); });
  reader.once('close', stop);
  reader.on('error', stop);
  output.on('error', stop);
  output.once('close', stop);
  process.once('SIGTERM', stop);
  process.once('SIGINT', stop);
  reader.once('close', () => {
    process.removeListener('SIGTERM', stop);
    process.removeListener('SIGINT', stop);
  });
}

if (require.main === module) {
  global.console = new Console(process.stderr);
  runBridge({ generation: process.argv[2] });
}

module.exports = { runBridge };
