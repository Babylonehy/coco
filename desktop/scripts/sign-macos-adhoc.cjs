const { execFileSync } = require('node:child_process');
const { readdirSync } = require('node:fs');
const path = require('node:path');
const { isFixedId, SERVICES, findSigner, verifyFixed } = require('./fixed-signing.cjs');

// Explicit electron-builder mac.sign hook for builds without a Developer ID.
// PyInstaller's loose executables live in Resources, outside the nested code
// locations traversed by codesign --verify --deep. Seal and verify them first.
function sign({ app, platform }, { appInfo }) {
  if (platform !== 'darwin' || process.platform !== 'darwin') {
    throw new Error('The signing hook only supports macOS desktop apps.');
  }

  const contents = path.join(app, 'Contents');
  const services = path.join(contents, 'Resources', 'service-dist', 'coco-services');
  const frameworks = path.join(contents, 'Frameworks');
  const entitlements = path.resolve(__dirname, '../assets/entitlements.mac.plist');
  const codesign = (...args) =>
    execFileSync('/usr/bin/codesign', args, { stdio: 'inherit' });
  // Fixed builds must never silently fall back to an ad-hoc signature.
  const signer = isFixedId(appInfo.id) ? findSigner() : null;
  const identity = signer ? [signer.hash, '--keychain', signer.keychain] : ['-'];
  const seal = (target, ...options) =>
    codesign('--force', '--sign', ...identity, '--timestamp=none', ...options, target);

  const backdrop = path.join(contents, 'Resources', 'suggestion-backdrop.node');
  seal(backdrop, '--identifier', `${appInfo.id}.suggestion-backdrop`);
  codesign('--verify', '--strict', backdrop);

  for (const service of SERVICES) {
    const target = path.join(services, service);
    seal(target, '--identifier', `${appInfo.id}.${service}`);
    codesign('--verify', '--strict', target);
  }

  const bundles = readdirSync(frameworks, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => path.join(frameworks, entry.name));
  for (const bundle of bundles.filter((item) => item.endsWith('.framework'))) {
    seal(bundle);
  }
  for (const helper of bundles.filter((item) => item.endsWith('.app'))) {
    seal(helper, '--entitlements', entitlements);
  }
  seal(app, '--entitlements', entitlements);
  if (signer) return verifyFixed(app, signer, appInfo.id);
  codesign('--verify', '--deep', '--strict', '-R', `=identifier "${appInfo.id}"`, app);
}

module.exports = { sign };
