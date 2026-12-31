const { execFileSync } = require('node:child_process');
const path = require('node:path');

// Node-API is ABI-stable across the Node build host and Electron runtime.
module.exports = function buildSuggestionBackdrop(resources) {
  const headers = path.resolve(path.dirname(process.execPath), '../include/node');
  execFileSync('/usr/bin/xcrun', [
    'clang', '-bundle', '-fobjc-arc', '-fblocks', '-O2', '-Wall',
    '-arch', 'arm64', '-arch', 'x86_64', '-mmacosx-version-min=12.0',
    '-I', headers, '-DNAPI_VERSION=8', '-framework', 'AppKit',
    '-undefined', 'dynamic_lookup',
    path.resolve(__dirname, '../native/suggestion-backdrop.m'),
    '-o', path.join(resources, 'suggestion-backdrop.node'),
  ], { stdio: 'inherit' });
};
