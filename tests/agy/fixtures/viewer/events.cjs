'use strict';

const { appendFileSync } = require('node:fs');

function record(event) {
  appendFileSync(process.env.SWITCHER_TEST_LOG, JSON.stringify({
    event, time: process.hrtime.bigint().toString()
  }) + '\n');
}

module.exports = { record };
