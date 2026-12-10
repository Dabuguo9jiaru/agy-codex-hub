'use strict';

const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const { createInterface } = require('node:readline');
const { PassThrough, Writable } = require('node:stream');
const test = require('node:test');
const { setTimeout: delay } = require('node:timers/promises');
const root = path.join(__dirname, '..', '..', 'codex_mcp', 'agy');
const contract = require(path.join(root, 'contracts', 'v1.json'));
const { runBridge } = require(path.join(root, 'bridge.cjs'));
const { resolveViewerDir } = require(path.join(root, 'viewer-config.cjs'));
const viewerDir = path.join(__dirname, 'fixtures', 'viewer');
const generation = 'test-generation';

function temporaryDirectory(t) {
  const dir = fs.mkdtempSync(path.join(__dirname, 'scratch-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function fixture(t, extraEnv = {}) {
  const dir = temporaryDirectory(t);
  const log = path.join(dir, 'events.log');
  fs.writeFileSync(log, '');
  const env = {
    ...process.env,
    AGY_CONTEXT_VIEWER_DIR: viewerDir,
    AGY_REMOTE_SWITCHER_DATA: path.join(dir, 'data'),
    AGY_SWITCHER_RESTART_DELAY_MS: '0',
    AGY_SWITCHER_RESTART_GO_TIMEOUT_MS: '2500',
    SWITCHER_TEST_LOG: log,
    SWITCHER_TEST_MODE: 'normal',
    ...extraEnv
  };
  const events = () => fs.readFileSync(log, 'utf8').trim().split('\n').filter(Boolean)
    .map((line) => JSON.parse(line).event);
  return { env, events };
}

function subprocess(t, script, env, args = [], nodeArgs = []) {
  const child = spawn(process.execPath, [...nodeArgs, script, ...args], {
    env, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true
  });
  const closed = once(child, 'close');
  t.after(async () => {
    if (child.exitCode === null && child.signalCode === null) child.kill();
    await closed;
  });
  return { child, closed };
}

function requestLine(id, method, params, gen = generation) {
  return JSON.stringify({ id, method, params, generation: gen }) + '\n';
}

function client(t, fix, script = path.join(root, 'bridge.cjs')) {
  const nodeArgs = fix.env.SWITCHER_TEST_FLUSH_GATE
    ? ['--require', path.join(__dirname, 'fixtures', 'hold-switch-flush.cjs')]
    : [];
  const { child, closed } = subprocess(t, script, fix.env, [generation], nodeArgs);
  const waiting = new Map();
  const seen = [];
  const restartChecks = [];
  let id = 0;
  let stderr = '';
  let busy = false;
  child.stderr.setEncoding('utf8').on('data', (chunk) => { stderr += chunk; });
  const reader = createInterface({ input: child.stdout });
  reader.on('line', (line) => {
    const message = JSON.parse(line);
    assert.equal(message.generation, generation);
    if (message.method === 'codex_busy_query') {
      if (message.reserve === true) restartChecks.push({ operation: 'reserve', token: message.checkId });
      child.stdin.write(JSON.stringify({
        generation, method: 'codex_busy_state', checkId: message.checkId, codexBusy: busy
      }) + '\n');
      return;
    }
    if (message.method === 'codex_restart_release') {
      restartChecks.push({ operation: 'release', token: message.checkId });
      return;
    }
    seen.push(message.id);
    assert.ok(waiting.has(message.id), 'unsolicited bridge reply');
    waiting.get(message.id)(message);
    waiting.delete(message.id);
  });
  return {
    child, seen, restartChecks,
    setBusy(value) { busy = value; },
    send(method, params = {}, gen = generation) {
      const requestId = ++id;
      const response = new Promise((resolve) => waiting.set(requestId, resolve));
      child.stdin.write(requestLine(requestId, method, params, gen));
      return response;
    },
    async finish() {
      child.stdin.end();
      assert.deepEqual(await closed, [0, null], stderr);
    }
  };
}

function assertShape(value, schema) {
  if (schema.$ref) return assertShape(value, contract.definitions[schema.$ref.split('/').at(-1)]);
  if (schema.anyOf) return assert.ok(schema.anyOf.some((option) => {
    try { assertShape(value, option); return true; } catch { return false; }
  }));
  if (schema.const !== undefined) return assert.equal(value, schema.const);
  if (schema.enum) assert.ok(schema.enum.includes(value));
  const type = value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value;
  assert.ok([schema.type].flat().includes(type));
  if (type === 'object') {
    for (const key of schema.required ?? []) assert.ok(Object.hasOwn(value, key), key);
    for (const [key, item] of Object.entries(value)) {
      assert.ok(Object.hasOwn(schema.properties, key), key);
      assertShape(item, schema.properties[key]);
    }
  } else if (type === 'array') {
    value.forEach((item) => assertShape(item, schema.items));
  }
}

async function eventually(predicate) {
  for (let attempt = 0; attempt < 175; attempt++) {
    if (predicate()) return;
    await delay(40);
  }
  assert.ok(predicate());
}

test('real bridge exposes v1 responses, rejects unknown methods and validates closed arguments', { timeout: 10_000 }, async (t) => {
  const fix = fixture(t);
  const rpc = client(t, fix);
  const legacy = (await rpc.send('get_overview')).result;
  assertShape(legacy, contract.tools.get_overview.outputSchema);
  assert.equal(legacy.active.email, 'first@example.test');
  assert.equal(legacy.viewerAvailable, true);
  assert.deepEqual((await rpc.send('get_overview', { includeAutoSwitch: false })).result, legacy);
  const overview = (await rpc.send('get_overview', { includeAutoSwitch: true })).result;
  assertShape(overview, contract.tools.get_overview.outputSchema);
  const { autoSwitch, ...remaining } = overview;
  assert.deepEqual(remaining, legacy);
  assert.equal(autoSwitch.enabled, false);
  const configured = (await rpc.send('set_auto_switch', { proactiveEarliestReset: true })).result;
  assertShape(configured, contract.tools.set_auto_switch.outputSchema);
  assert.deepEqual(configured.autoSwitch, { ...autoSwitch, proactiveEarliestReset: true });
  const refresh = (await rpc.send('refresh_quota', { accountId: 'first' })).result;
  assertShape(refresh, contract.tools.refresh_quota.outputSchema);
  assert.equal(refresh.status, 'unchanged');
  const already = (await rpc.send('switch_account', { accountId: 'first' })).result;
  assertShape(already, contract.tools.switch_account.outputSchema);
  assert.equal(already.status, 'already_active');
  for (const [method, params] of [
    ['open_switcher', {}], ['tools/list', {}], ['get_overview', { includeAutoSwitch: 'true' }],
    ['get_overview', null], ['get_overview', { extra: true }], ['set_auto_switch', {}],
    ['set_auto_switch', { enabled: 1 }], ['refresh_quota', { accountId: '' }],
    ['refresh_quota', { accountId: 'x'.repeat(257) }], ['switch_account', {}],
    ['switch_account', { accountId: 'backup', confirmationId: 'x'.repeat(129) }]
  ]) assert.equal((await rpc.send(method, params)).error, 'invalid_request', method);
  await rpc.finish();
  assert.deepEqual(fix.events(), []);
});

test('invalid and absent Viewer return fixed diagnostic codes', { timeout: 10_000 }, async (t) => {
  const invalid = client(t, fixture(t, { AGY_CONTEXT_VIEWER_DIR: '' }));
  assert.equal((await invalid.send('get_overview')).result.viewerError, 'viewer_invalid');
  await invalid.finish();

  const isolated = temporaryDirectory(t);
  const sidecar = path.join(isolated, 'project', 'codex_mcp', 'agy');
  fs.cpSync(root, sidecar, { recursive: true });
  const fix = fixture(t, { USERPROFILE: isolated, HOME: isolated });
  delete fix.env.AGY_CONTEXT_VIEWER_DIR;
  const missing = client(t, fix, path.join(sidecar, 'bridge.cjs'));
  const result = (await missing.send('get_overview')).result;
  assert.equal(result.viewerError, 'viewer_not_found');
  assert.equal(result.viewerAvailable, false);
  assert.deepEqual(result.accounts, []);
  await missing.finish();
});

test('real background switch queries Codex and releases immediately after commit', { timeout: 16_000 }, async (t) => {
  const fix = fixture(t, { SWITCHER_TEST_MODE: 'auto-switch' });
  const rpc = client(t, fix);
  rpc.setBusy(true);
  assert.equal((await rpc.send('set_auto_switch', { enabled: true })).result.autoSwitch.enabled, true);
  let overview = (await rpc.send('get_overview', { includeAutoSwitch: true })).result;
  assert.equal(overview.autoSwitch.reasonCode, 'deferred_codex_busy');
  assert.deepEqual(fix.events(), []);
  rpc.setBusy(false);
  // Re-enable polling with a config change to start a fresh, unblocked observation.
  await rpc.send('set_auto_switch', { enabled: false });
  await rpc.send('set_auto_switch', { enabled: true });
  await eventually(() => fix.events().includes('mock-relaunch'));
  await eventually(() => rpc.restartChecks.length === 2);
  assert.equal(typeof rpc.restartChecks[0].token, 'string');
  assert.deepEqual(rpc.restartChecks, [
    { operation: 'reserve', token: rpc.restartChecks[0].token },
    { operation: 'release', token: rpc.restartChecks[0].token }
  ]);
  overview = (await rpc.send('get_overview', { includeAutoSwitch: true })).result;
  assert.equal(overview.autoSwitch.lastEvent.trigger, 'quota_blocked');
  assert.equal(overview.autoSwitch.lastEvent.outcome, 'restart_scheduled');
  assert.ok(!JSON.stringify(overview).includes('private-protocol-'));
  await rpc.finish();
  assert.deepEqual(rpc.seen, [1, 2, 3, 4, 5]);
});

test('manual response stages the real worker and release is generation-bound and single-use', { timeout: 10_000 }, async (t) => {
  const fix = fixture(t, { AGY_SWITCHER_RESTART_DELAY_MS: '300' });
  const rpc = client(t, fix);
  const staged = await rpc.send('switch_account', { accountId: 'backup' });
  assertShape(staged.result, contract.tools.switch_account.outputSchema);
  assert.equal(staged.result.status, 'restart_scheduled');
  assert.equal(new URL(staged.result.handoffUrl).searchParams.get('Email'), 'backup+test@example.test');
  assert.equal(typeof staged.releaseId, 'string');
  assert.ok(!JSON.stringify(staged.result).includes(staged.releaseId));
  assert.deepEqual(fix.events(), ['switch-called', 'worker-ready']);
  const params = { releaseId: staged.releaseId };
  assert.equal((await rpc.send('release_restart', params, 'stale')).error, 'invalid_generation');
  assert.equal((await rpc.send('release_restart', { releaseId: 'wrong' })).accepted, false);
  assert.deepEqual(fix.events(), ['switch-called', 'worker-ready']);
  assert.equal((await rpc.send('release_restart', params)).accepted, true);
  assert.equal((await rpc.send('release_restart', params)).accepted, false);
  await rpc.finish();
  await eventually(() => fix.events().includes('mock-relaunch'));
  assert.deepEqual(fix.events(), ['switch-called', 'worker-ready', 'worker-received-go', 'mock-relaunch']);
});

test('abort and supervisor EOF persist the committed switch failure across bridge generations', { timeout: 10_000 }, async (t) => {
  for (const abort of [true, false]) {
    const fix = fixture(t);
    const rpc = client(t, fix);
    const staged = await rpc.send('switch_account', { accountId: 'backup' });
    const failed = {
      status: 'failed', targetEmail: 'backup+test@example.test', rollback: 'unconfirmed', messageCode: 'switch_aborted'
    };
    if (abort) {
      const params = { releaseId: staged.releaseId };
      assert.equal((await rpc.send('abort_restart', params)).accepted, true);
      assert.equal((await rpc.send('release_restart', params)).accepted, false);
      assert.deepEqual((await rpc.send('get_overview')).result.switchState, failed);
    }
    await rpc.finish();
    const reopened = client(t, fix);
    assert.deepEqual((await reopened.send('get_overview')).result.switchState, failed);
    const blocked = (await reopened.send('switch_account', { accountId: 'first' })).result;
    assert.equal(blocked.status, 'blocked');
    assert.equal(blocked.rollback, 'unconfirmed');
    assert.equal(blocked.reason, 'switch_aborted');
    await reopened.finish();
    assert.deepEqual(fix.events(), ['switch-called', 'worker-ready']);
  }
});

test('an expired manual handoff blocks further switches without sending go', { timeout: 10_000 }, async (t) => {
  const fix = fixture(t);
  const script = path.join(temporaryDirectory(t), 'short-timeout.cjs');
  fs.writeFileSync(script, `
    const { runBridge } = require(${JSON.stringify(path.join(root, 'bridge.cjs'))});
    runBridge({ generation: process.argv[2], releaseTimeoutMs: 100 });
  `);
  const rpc = client(t, fix, script);
  const staged = await rpc.send('switch_account', { accountId: 'backup' });
  assert.equal(staged.result.status, 'restart_scheduled');
  let state;
  for (let attempt = 0; attempt < 30; attempt++) {
    state = (await rpc.send('get_overview')).result.switchState;
    if (state.status === 'failed') break;
    await delay(20);
  }
  assert.deepEqual(state, {
    status: 'failed', targetEmail: 'backup+test@example.test', rollback: 'unconfirmed', messageCode: 'switch_aborted'
  });
  assert.equal((await rpc.send('release_restart', { releaseId: staged.releaseId })).accepted, false);
  assert.equal((await rpc.send('switch_account', { accountId: 'first' })).result.reason, 'switch_aborted');
  await rpc.finish();
  assert.deepEqual(fix.events(), ['switch-called', 'worker-ready']);
});

test('failed switch after worker readiness restores credentials without release', { timeout: 10_000 }, async (t) => {
  const fix = fixture(t, { SWITCHER_TEST_MODE: 'failed-switch' });
  const rpc = client(t, fix);
  const switched = await rpc.send('switch_account', { accountId: 'backup' });
  assert.equal(switched.result.status, 'failed');
  assert.equal(switched.result.rollback, 'reported_restored');
  assert.ok(!Object.hasOwn(switched, 'releaseId'));
  assert.ok(!JSON.stringify(switched).includes('fixture-only secret'));
  await rpc.finish();
  assert.deepEqual(fix.events(), ['switch-called', 'worker-ready', 'credentials-restored']);
});

test('release rejects a real worker that exits after staging', { timeout: 10_000 }, async (t) => {
  const gate = path.join(temporaryDirectory(t), 'flush.gate');
  const fix = fixture(t, {
    SWITCHER_TEST_FLUSH_GATE: gate, SWITCHER_TEST_MODE: 'worker-exit', AGY_SWITCHER_RESTART_GO_TIMEOUT_MS: '10000'
  });
  const rpc = client(t, fix);
  const staged = await rpc.send('switch_account', { accountId: 'backup' });
  const marker = fix.events().find((event) => event.startsWith('worker-pid:'));
  assert.match(marker ?? '', /^worker-pid:[1-9]\d*$/);
  process.kill(Number(marker.split(':')[1]));
  await eventually(() => fix.events().includes('server-observed-worker-exit'));
  fs.writeFileSync(gate, '');
  assert.equal((await rpc.send('release_restart', { releaseId: staged.releaseId })).accepted, false);
  await rpc.finish();
  assert.ok(!fix.events().includes('worker-received-go'));
});

test('write failure and release timeout abort a staged handle', async () => {
  for (const failWrite of [true, false]) {
    const input = new PassThrough();
    const aborted = Promise.withResolvers();
    let committed = false;
    const output = new Writable({
      highWaterMark: 1,
      write(chunk, encoding, callback) {
        if (failWrite) callback(new Error('Fixture output pipe closed'));
        else callback();
      }
    });
    runBridge({ input, output, generation, releaseTimeoutMs: 25, createAdapter: () => ({
      async switchAccount() {
        return {
          result: { status: 'restart_scheduled' },
          afterResponseFlushed() { committed = true; },
          abortRestart() { aborted.resolve(); }
        };
      },
      close() {}
    }) });
    input.write(requestLine(1, 'switch_account', { accountId: 'backup' }));
    await aborted.promise;
    assert.equal(committed, false);
    input.end();
  }
});

test('worker exits cleanly without relaunch on EOF, partial command, malformed JSON, or timeout', { timeout: 10_000 }, async (t) => {
  for (const input of ['', '{"command":"go"}', '{not-json\n', null]) {
    const fix = fixture(t);
    const worker = subprocess(t, path.join(root, 'restart-worker.cjs'), fix.env, ['--go-timeout-ms', '250']);
    const [ready] = await once(worker.child.stdout, 'data');
    assert.equal(ready.toString('utf8'), '{"event":"ready"}\n');
    if (input !== null) worker.child.stdin.end(input);
    assert.deepEqual(await worker.closed, [0, null]);
    assert.deepEqual(fix.events(), []);
  }
});

test('Viewer discovery prefers installed plugins and strictly validates the explicit override', (t) => {
  const homeDir = temporaryDirectory(t);
  const plugins = path.join(homeDir, '.gemini', 'config', 'plugins');
  const first = path.join(plugins, 'context-viewer');
  const second = path.join(plugins, 'context-meter');
  fs.cpSync(viewerDir, second, { recursive: true });
  fs.mkdirSync(path.join(first, 'meter-accounts.js'), { recursive: true });
  assert.equal(resolveViewerDir(undefined, { homeDir, env: {} }), second);
  fs.rmdirSync(path.join(first, 'meter-accounts.js'));
  fs.cpSync(viewerDir, first, { recursive: true });
  assert.equal(resolveViewerDir(undefined, { homeDir, env: {} }), first);
  assert.equal(resolveViewerDir(undefined, { homeDir, env: { AGY_CONTEXT_VIEWER_DIR: second } }), second);
  assert.throws(() => resolveViewerDir(undefined, {
    homeDir, env: { AGY_CONTEXT_VIEWER_DIR: 'missing-explicit-viewer' }, allowMissing: true
  }), { code: 'viewer_invalid' });
});
