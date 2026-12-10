'use strict';

const { record } = require('./events.cjs');

if (process.argv[1]?.endsWith('restart-worker.cjs')) {
  let command = '';
  process.stdin.on('data', (chunk) => {
    command += chunk;
    if (command.includes('{"command":"go"}\n')) record('worker-received-go');
  });
}

exports.resolveDesktopExecutable = () => process.execPath;
exports.relaunchDesktopHost = () => {
  record('mock-relaunch');
  return { ok: true };
};
