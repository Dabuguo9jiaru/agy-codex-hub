'use strict';

const path = require('node:path');
const { spawn } = require('node:child_process');

function stageRestartWorker({ viewerDir, readyTimeoutMs = 5000, delayMs, stateDir }) {
  const args = [path.join(__dirname, 'restart-worker.cjs'), '--viewer-dir', viewerDir];
  if (delayMs !== undefined) args.push('--delay-ms', String(delayMs));
  const child = spawn(process.execPath, args, {
    detached: true,
    windowsHide: true,
    stdio: ['pipe', 'pipe', 'pipe'],
    env: stateDir ? { ...process.env, AG_METER_STATE_DIR: stateDir } : process.env
  });

  return new Promise((resolve, reject) => {
    let waiting = true;
    let aborted = false;
    let unavailable = false;
    let sent = false;
    let buffer = '';
    const timer = setTimeout(fail, readyTimeoutMs);

    function isAlive() {
      if (aborted || unavailable || child.killed
        || child.exitCode !== null || child.signalCode !== null
        || !(sent || child.stdin.writable)) {
        return false;
      }
      if (Number.isInteger(child.pid) && child.pid > 0) {
        try {
          process.kill(child.pid, 0);
        } catch (err) {
          if (err?.code !== 'EPERM') return false;
        }
      }
      return true;
    }

    function abort() {
      if (aborted || sent) return;
      aborted = true;
      child.stdin.destroy();
      if (child.exitCode === null && child.signalCode === null) child.kill();
    }

    function fail() {
      if (!waiting) return;
      waiting = false;
      clearTimeout(timer);
      abort();
      reject(new Error('Restart worker did not become ready.'));
    }

    function onUnavailable() {
      unavailable = true;
      fail();
    }

    function sendGo(onWriteError, onWritten) {
      if (sent || !isAlive()) return false;
      // A first check can only confirm that the pipe is writable. The end
      // callback catches a worker exit racing with the actual pipe write.
      try {
        child.stdin.end('{"command":"go"}\n', 'utf8', (error) => {
          if (error) onWriteError?.();
          else onWritten?.();
        });
      } catch {
        return false;
      }
      sent = true;
      child.unref();
      child.stdout.unref?.();
      child.stderr.unref?.();
      return true;
    }

    function onData(chunk) {
      buffer += chunk;
      const newline = buffer.indexOf('\n');
      if (newline === -1 && buffer.length <= 1024) return;
      try {
        if (newline === -1 || JSON.parse(buffer.slice(0, newline))?.event !== 'ready') return fail();
      } catch {
        return fail();
      }
      waiting = false;
      clearTimeout(timer);
      child.stdout.removeListener('data', onData);
      child.stdout.resume();
      resolve({ isAlive, sendGo, abort });
    }

    child.stdout.setEncoding('utf8').on('data', onData);
    child.stderr.resume();
    child.once('error', onUnavailable);
    child.once('exit', onUnavailable);
    child.stdout.once('end', onUnavailable);
    child.stdout.on('error', onUnavailable);
    child.stderr.on('error', onUnavailable);
    child.stdin.on('error', onUnavailable);
  });
}

module.exports = { stageRestartWorker };
