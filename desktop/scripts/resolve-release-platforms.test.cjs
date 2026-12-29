const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {
  resolveReleasePlatforms,
  shouldRunMacosFallback,
  shouldRunRelease,
} = require('./resolve-release-platforms.cjs');

test('resolveReleasePlatforms maps macos, windows, all, and default empty input', () => {
  assert.deepEqual(resolveReleasePlatforms('macos'), {
    buildMacos: true,
    buildWindows: false,
  });
  assert.deepEqual(resolveReleasePlatforms('windows'), {
    buildMacos: false,
    buildWindows: true,
  });
  assert.deepEqual(resolveReleasePlatforms('all'), {
    buildMacos: true,
    buildWindows: true,
  });
  assert.deepEqual(resolveReleasePlatforms(''), {
    buildMacos: true,
    buildWindows: true,
  });
  assert.deepEqual(resolveReleasePlatforms(undefined), {
    buildMacos: true,
    buildWindows: true,
  });
});

test('resolveReleasePlatforms rejects unsupported platform values', () => {
  for (const bad of ['linux', 'macos-14', 'darwin']) {
    assert.throws(
      () => resolveReleasePlatforms(bad),
      /Unsupported platforms value/,
    );
  }
});

test('shouldRunMacosFallback triggers on runner acquisition timeout or pre-start failure only', () => {
  // Runner acquisition timeout (cancelled before first step ran)
  assert.equal(
    shouldRunMacosFallback({
      prepareResult: 'success',
      buildMacos: 'true',
      primaryResult: 'cancelled',
      primaryStarted: '',
    }),
    true,
  );

  // Runner acquisition failure before first step ran
  assert.equal(
    shouldRunMacosFallback({
      prepareResult: 'success',
      buildMacos: 'true',
      primaryResult: 'failure',
      primaryStarted: '',
    }),
    true,
  );

  // Real mid-build failure after runner was acquired -> must NOT re-run on macos-14
  assert.equal(
    shouldRunMacosFallback({
      prepareResult: 'success',
      buildMacos: 'true',
      primaryResult: 'failure',
      primaryStarted: 'true',
    }),
    false,
  );

  // Mid-build cancellation after runner was acquired -> must NOT re-run on macos-14
  assert.equal(
    shouldRunMacosFallback({
      prepareResult: 'success',
      buildMacos: 'true',
      primaryResult: 'cancelled',
      primaryStarted: 'true',
    }),
    false,
  );

  // Primary succeeded -> no fallback needed
  assert.equal(
    shouldRunMacosFallback({
      prepareResult: 'success',
      buildMacos: 'true',
      primaryResult: 'success',
      primaryStarted: 'true',
    }),
    false,
  );

  // macOS not requested -> no fallback
  assert.equal(
    shouldRunMacosFallback({
      prepareResult: 'success',
      buildMacos: 'false',
      primaryResult: 'skipped',
      primaryStarted: '',
    }),
    false,
  );

  // prepare failed -> no fallback
  assert.equal(
    shouldRunMacosFallback({
      prepareResult: 'failure',
      buildMacos: 'true',
      primaryResult: 'cancelled',
      primaryStarted: '',
    }),
    false,
  );
});

test('shouldRunRelease gates release across all platform and fallback combinations', () => {
  // all: windows + primary macOS succeeded
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'true',
      buildMacos: 'true',
      windowsResult: 'success',
      macosPrimaryResult: 'success',
      macosFallbackResult: 'skipped',
    }),
    true,
  );

  // all: windows succeeded, primary macOS cancelled (no runner), fallback macOS succeeded
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'true',
      buildMacos: 'true',
      windowsResult: 'success',
      macosPrimaryResult: 'cancelled',
      macosFallbackResult: 'success',
    }),
    true,
  );

  // all: windows failed even though macOS succeeded -> block release
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'true',
      buildMacos: 'true',
      windowsResult: 'failure',
      macosPrimaryResult: 'success',
      macosFallbackResult: 'skipped',
    }),
    false,
  );

  // all: primary macOS failed mid-build (fallback skipped) -> block release
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'true',
      buildMacos: 'true',
      windowsResult: 'success',
      macosPrimaryResult: 'failure',
      macosFallbackResult: 'skipped',
    }),
    false,
  );

  // all: both primary and fallback macOS failed/cancelled -> block release
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'true',
      buildMacos: 'true',
      windowsResult: 'success',
      macosPrimaryResult: 'cancelled',
      macosFallbackResult: 'failure',
    }),
    false,
  );

  // macos-only: primary succeeded
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'false',
      buildMacos: 'true',
      windowsResult: 'skipped',
      macosPrimaryResult: 'success',
      macosFallbackResult: 'skipped',
    }),
    true,
  );

  // macos-only: fallback succeeded
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'false',
      buildMacos: 'true',
      windowsResult: 'skipped',
      macosPrimaryResult: 'cancelled',
      macosFallbackResult: 'success',
    }),
    true,
  );

  // windows-only: windows succeeded, both macOS jobs skipped
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'true',
      buildMacos: 'false',
      windowsResult: 'success',
      macosPrimaryResult: 'skipped',
      macosFallbackResult: 'skipped',
    }),
    true,
  );

  // windows-only: windows failed
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'true',
      buildMacos: 'false',
      windowsResult: 'failure',
      macosPrimaryResult: 'skipped',
      macosFallbackResult: 'skipped',
    }),
    false,
  );

  // prepare failed -> always block release
  assert.equal(
    shouldRunRelease({
      prepareResult: 'failure',
      buildWindows: 'true',
      buildMacos: 'true',
      windowsResult: 'success',
      macosPrimaryResult: 'success',
      macosFallbackResult: 'skipped',
    }),
    false,
  );

  // neither platform enabled -> fail closed
  assert.equal(
    shouldRunRelease({
      prepareResult: 'success',
      buildWindows: 'false',
      buildMacos: 'false',
      windowsResult: 'skipped',
      macosPrimaryResult: 'skipped',
      macosFallbackResult: 'skipped',
    }),
    false,
  );
});

test('release.yml and _package-platform.yml wire up macos-15 -> macos-14 fallback cleanly', () => {
  const repoRoot = path.resolve(__dirname, '../..');
  const releaseYml = fs.readFileSync(
    path.join(repoRoot, '.github/workflows/release.yml'),
    'utf8',
  );
  const packagePlatformYml = fs.readFileSync(
    path.join(repoRoot, '.github/workflows/_package-platform.yml'),
    'utf8',
  );

  // Reusable workflow contract
  assert.match(packagePlatformYml, /workflow_call:/);
  assert.match(packagePlatformYml, /id:\s*mark_started/);
  assert.match(packagePlatformYml, /value:\s*\$\{\{\s*jobs\.package\.outputs\.started\s*\}\}/);
  assert.doesNotMatch(packagePlatformYml, /\bmatrix\./);

  // Release workflow jobs & runner assignments
  assert.match(releaseYml, /package_windows:/);
  assert.match(releaseYml, /os:\s*windows-latest/);
  assert.match(releaseYml, /package_macos_primary:/);
  assert.match(releaseYml, /os:\s*macos-15/);
  assert.match(releaseYml, /package_macos_fallback:/);
  assert.match(releaseYml, /os:\s*macos-14/);
  assert.match(releaseYml, /uses:\s*\.\/\.github\/workflows\/_package-platform\.yml/);
  assert.match(
    releaseYml,
    /needs:\s*\[prepare,\s*package_windows,\s*package_macos_primary,\s*package_macos_fallback\]/,
  );

  // Existing triggers preserved
  assert.match(releaseYml, /workflow_dispatch:/);
  assert.match(releaseYml, /push:\s*\n\s*tags:\s*\n\s*-\s*"v\*"/);
  assert.match(releaseYml, /workflow_call:/);
});
