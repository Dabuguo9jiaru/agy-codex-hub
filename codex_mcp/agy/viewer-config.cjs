'use strict';

const { statSync } = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const SIBLING_VIEWER_DIR = path.resolve(__dirname, '..', '..', '..', 'antigravity-context-viewer');
const viewerError = (code) => Object.assign(new Error(code), { code });
const REQUIRED_MODULES = {
  accounts: 'meter-accounts.js',
  collector: 'meter-collector.js',
  launcher: 'launcher-config.js'
};

function resolveViewerDir(viewerDir, {
  homeDir = os.homedir(), env = process.env, viewerModules, allowMissing = false
} = {}) {
  if (viewerDir === undefined) viewerDir = env.AGY_CONTEXT_VIEWER_DIR;
  const requiredFiles = Object.entries(REQUIRED_MODULES)
    .filter(([key]) => !viewerModules?.[key])
    .map(([, file]) => file);
  const valid = (dir) => requiredFiles.every((file) => {
    try {
      return statSync(path.join(dir, file)).isFile();
    } catch {
      return false;
    }
  });

  if (viewerDir !== undefined) {
    if (typeof viewerDir === 'string' && viewerDir.trim() && valid(path.resolve(viewerDir))) {
      return path.resolve(viewerDir);
    }
    throw viewerError('viewer_invalid');
  }

  const plugins = path.join(homeDir, '.gemini', 'config', 'plugins');
  const candidates = [path.join(plugins, 'context-viewer'), path.join(plugins, 'context-meter'), SIBLING_VIEWER_DIR];
  const detected = candidates.find(valid);
  if (detected) return path.resolve(detected);
  if (allowMissing) return null;
  throw viewerError('viewer_not_found');
}

function loadViewerModule(viewerDir, filename, exports, injected) {
  try {
    const mod = injected ?? require(path.join(viewerDir, filename));
    if (!exports.every((name) => typeof mod[name] === 'function')) throw new Error();
    return mod;
  } catch {
    throw viewerError('viewer_invalid');
  }
}

module.exports = { resolveViewerDir, loadViewerModule };
