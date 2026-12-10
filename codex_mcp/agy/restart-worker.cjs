'use strict';

const { parseArgs } = require('node:util');
const { setTimeout: delay } = require('node:timers/promises');
const { resolveViewerDir, loadViewerModule } = require('./viewer-config.cjs');

function milliseconds(value, fallback) {
  if (value === undefined) return fallback;
  if (!/^\d+$/.test(String(value)) || Number(value) > 2_147_483_647) {
    throw new Error('Invalid restart timing configuration.');
  }
  return Number(value);
}

function waitForGo(input, output, timeoutMs) {
  return new Promise((resolve) => {
    let buffer = '';
    const timer = setTimeout(() => finish(false), timeoutMs);
    const abort = () => finish(false);

    function finish(go) {
      clearTimeout(timer);
      input.removeListener('data', onData);
      input.removeListener('end', abort);
      input.removeListener('close', abort);
      input.removeListener('error', abort);
      input.pause();
      resolve(go);
    }

    function onData(chunk) {
      buffer += chunk;
      const newline = buffer.indexOf('\n');
      if (newline === -1 && buffer.length <= 1024) return;
      let go = false;
      if (newline >= 0 && newline <= 1024) {
        try {
          go = JSON.parse(buffer.slice(0, newline))?.command === 'go';
        } catch {
          // A malformed command aborts the staged restart.
        }
      }
      finish(go);
    }

    input.setEncoding('utf8');
    input.on('data', onData);
    input.once('end', abort);
    input.once('close', abort);
    input.once('error', abort);
    output.write('{"event":"ready"}\n', 'utf8', (error) => {
      if (error) abort();
    });
  });
}

async function main() {
  const { values } = parseArgs({
    options: {
      'viewer-dir': { type: 'string' },
      'delay-ms': { type: 'string' },
      'go-timeout-ms': { type: 'string' }
    }
  });
  const viewerDir = resolveViewerDir(values['viewer-dir']);
  const delayMs = milliseconds(values['delay-ms'] ?? process.env.AGY_SWITCHER_RESTART_DELAY_MS, 1300);
  const timeoutMs = milliseconds(values['go-timeout-ms'] ?? process.env.AGY_SWITCHER_RESTART_GO_TIMEOUT_MS, 60_000);
  const launcher = loadViewerModule(viewerDir, 'launcher-config.js', ['relaunchDesktopHost']);
  if (!await waitForGo(process.stdin, process.stdout, timeoutMs)) return;
  await delay(delayMs);
  const result = await launcher.relaunchDesktopHost();
  if (result?.ok === false) throw new Error('Desktop restart failed.');
}

if (require.main === module) {
  const { Console } = require('node:console');
  global.console = new Console(process.stderr);
  process.stdout.on('error', () => {});
  main().catch(() => {
    process.stderr.write('Could not initialize or relaunch the desktop restart worker.\n');
    process.exitCode = 1;
  }).finally(() => process.stdin.destroy());
}
