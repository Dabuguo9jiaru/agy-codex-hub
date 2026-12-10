'use strict';

const { existsSync } = require('node:fs');
const { record } = require('./viewer/events.cjs');

if (process.env.SWITCHER_TEST_MODE === 'worker-exit') {
  const childProcess = require('node:child_process');
  const { spawn } = childProcess;
  childProcess.spawn = (...args) => {
    const child = spawn(...args);
    record(`worker-pid:${child.pid}`);
    child.once('exit', () => record('server-observed-worker-exit'));
    return child;
  };
}

const output = process.stdout;
const write = output.write;
output.write = function (line, encoding, callback) {
  if (typeof line !== 'string' || !line.includes('"status":"restart_scheduled"')) {
    return write.apply(this, arguments);
  }
  return write.call(this, line, encoding, (error) => {
    if (error) return callback(error);
    const deadline = Date.now() + 3000;
    function release() {
      if (existsSync(process.env.SWITCHER_TEST_FLUSH_GATE)) {
        record('stdout-write-callback');
        callback();
      } else if (Date.now() >= deadline) {
        callback(new Error('Timed out waiting for the test client to receive the response.'));
      } else {
        setTimeout(release, 10);
      }
    }
    release();
  });
};
