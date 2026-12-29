const { appendFileSync } = require('node:fs');

const MACOS_SIGNING_SECRETS = Object.freeze([
  'MAC_CERT',
  'MAC_CERT_PWD',
  'APPLE_API_KEY_P8',
  'APPLE_API_KEY_ID',
  'APPLE_API_ISSUER',
]);

/**
 * Determine whether macOS code signing and Apple notarization can run based on
 * the configured release secrets.
 *
 * Signing is enabled only when all 5 required secrets are non-empty. When none
 * or only a subset are configured, signing and notarization are skipped so CI
 * can still produce unsigned `.dmg` and `.zip` installers.
 */
function resolveMacosSigning(env = process.env) {
  const missingSecrets = MACOS_SIGNING_SECRETS.filter(
    (name) => String(env?.[name] ?? '').trim().length === 0,
  );
  const signingEnabled = missingSecrets.length === 0;
  const warningMessage = signingEnabled
    ? null
    : `Missing macOS signing/notarization secrets (${missingSecrets.join(', ')}). Skipping code signing and Apple notarization; building unsigned macOS installers.`;

  return {
    signingEnabled,
    missingSecrets,
    warningMessage,
  };
}

function runCli(env = process.env, { stdout = process.stdout } = {}) {
  const result = resolveMacosSigning(env);

  if (env?.GITHUB_OUTPUT) {
    appendFileSync(
      env.GITHUB_OUTPUT,
      `signing_enabled=${result.signingEnabled}\n`,
    );
  }

  if (result.signingEnabled) {
    stdout.write(
      'All macOS signing and notarization secrets are configured; building signed and notarized installers.\n',
    );
  } else {
    stdout.write(`::warning::${result.warningMessage}\n`);
  }

  return result;
}

if (require.main === module) {
  runCli();
}

module.exports = {
  MACOS_SIGNING_SECRETS,
  resolveMacosSigning,
  runCli,
};
