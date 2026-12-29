/**
 * Resolve release target platform flags from the `platforms` workflow input.
 *
 * Supports `'macos'`, `'windows'`, and `'all'` (default when empty/omitted).
 */
function resolveReleasePlatforms(platformsInput) {
  const normalized = String(platformsInput ?? '').trim() || 'all';

  switch (normalized) {
    case 'macos':
      return { buildMacos: true, buildWindows: false };
    case 'windows':
      return { buildMacos: false, buildWindows: true };
    case 'all':
      return { buildMacos: true, buildWindows: true };
    default:
      throw new Error(`Unsupported platforms value: ${normalized}`);
  }
}

function isTrueOutput(value) {
  return value === true || value === 'true';
}

/**
 * Mirror the `package_macos_fallback` job `if:` condition in `.github/workflows/release.yml`.
 *
 * Triggers `macos-14` only when `prepare` succeeded, macOS is enabled, and
 * `package_macos_primary` (`macos-15`) failed to acquire a runner (cancelled or
 * failed before its first `mark_started` step ran).
 */
function shouldRunMacosFallback({
  prepareResult,
  buildMacos,
  primaryResult,
  primaryStarted = '',
}) {
  return (
    prepareResult === 'success' &&
    isTrueOutput(buildMacos) &&
    (primaryResult === 'cancelled' || primaryResult === 'failure') &&
    !isTrueOutput(primaryStarted)
  );
}

/**
 * Mirror the `release` job `if:` condition in `.github/workflows/release.yml`.
 *
 * Requires `prepare` to succeed, at least one platform to be enabled, Windows
 * packaging to succeed when enabled, and either primary or fallback macOS
 * packaging to succeed when enabled.
 */
function shouldRunRelease({
  prepareResult,
  buildWindows,
  buildMacos,
  windowsResult = 'skipped',
  macosPrimaryResult = 'skipped',
  macosFallbackResult = 'skipped',
}) {
  const wantWindows = isTrueOutput(buildWindows);
  const wantMacos = isTrueOutput(buildMacos);

  return (
    prepareResult === 'success' &&
    (wantWindows || wantMacos) &&
    (!wantWindows || windowsResult === 'success') &&
    (!wantMacos ||
      macosPrimaryResult === 'success' ||
      macosFallbackResult === 'success')
  );
}

module.exports = {
  resolveReleasePlatforms,
  shouldRunMacosFallback,
  shouldRunRelease,
};
