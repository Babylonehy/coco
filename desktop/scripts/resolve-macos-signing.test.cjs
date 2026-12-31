const { test } = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { sign } = require('./sign-macos-adhoc.cjs');
const buildSuggestionBackdrop = require('./build-suggestion-backdrop.cjs');
const {
  MACOS_SIGNING_SECRETS,
  resolveMacosSigning,
} = require('./resolve-macos-signing.cjs');

function fullSecrets() {
  return {
    MAC_CERT: 'base64-cert',
    MAC_CERT_PWD: 'cert-password',
    APPLE_API_KEY_P8: 'base64-p8',
    APPLE_API_KEY_ID: 'ABC1234567',
    APPLE_API_ISSUER: '12345678-1234-1234-1234-123456789abc',
  };
}

test('ad-hoc signing seals helpers and services before the outer bundle', {
  skip: process.platform !== 'darwin',
}, (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'coco-sign-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const app = path.join(dir, 'Coco Test.app');
  const id = 'local.coco.sign-test';
  const executable = path.join(dir, 'fixture');
  execFileSync('/usr/bin/clang', ['-x', 'c', '-', '-o', executable], {
    input: 'int main(void) { return 0; }',
  });
  const bundle = (root, identifier) => {
    const contents = path.join(root, 'Contents');
    fs.mkdirSync(path.join(contents, 'MacOS'), { recursive: true });
    fs.copyFileSync(executable, path.join(contents, 'MacOS', 'fixture'));
    fs.writeFileSync(path.join(contents, 'Info.plist'), `<plist version="1.0"><dict>
      <key>CFBundleIdentifier</key><string>${identifier}</string>
      <key>CFBundlePackageType</key><string>APPL</string>
      <key>CFBundleExecutable</key><string>fixture</string>
    </dict></plist>`);
  };
  const helper = path.join(app, 'Contents', 'Frameworks', 'Coco Helper.app');
  bundle(app, id);
  bundle(helper, `${id}.helper`);
  const services = path.join(app, 'Contents', 'Resources', 'service-dist', 'coco-services');
  fs.mkdirSync(services, { recursive: true });
  const resources = path.join(app, 'Contents', 'Resources');
  buildSuggestionBackdrop(resources);
  for (const name of ['sensing-server', 'tutor-server', 'personalization-worker',
    'wake-word-worker', 'screen-history-worker', 'screen-capture-worker']) {
    fs.copyFileSync(executable, path.join(services, name));
  }
  sign({ app, platform: 'darwin' }, { appInfo: { id } });
  const verify = (target, identifier) => execFileSync('/usr/bin/codesign',
    ['--verify', '--deep', '--strict', '-R', `=identifier "${identifier}"`, target],
    { stdio: 'pipe' });
  verify(app, id);
  verify(helper, `${id}.helper`);
  verify(path.join(resources, 'suggestion-backdrop.node'), `${id}.suggestion-backdrop`);
  const worker = path.join(services, 'screen-history-worker');
  verify(worker, `${id}.screen-history-worker`);
  fs.appendFileSync(worker, 'changed');
  assert.throws(() => verify(app, id));
});

test('resolveMacosSigning enables signing when all 5 secrets are present', () => {
  const result = resolveMacosSigning(fullSecrets());
  assert.deepEqual(result, {
    signingEnabled: true,
    missingSecrets: [],
    warningMessage: null,
  });
});

test('resolveMacosSigning disables signing and lists all 5 secrets when none are set', () => {
  const result = resolveMacosSigning({});
  assert.equal(result.signingEnabled, false);
  assert.deepEqual(result.missingSecrets, [...MACOS_SIGNING_SECRETS]);
  assert.ok(result.warningMessage);
  for (const name of MACOS_SIGNING_SECRETS) {
    assert.match(result.warningMessage, new RegExp(name));
  }
  assert.match(result.warningMessage, /ad-hoc signing without Apple notarization/i);
});

test('resolveMacosSigning disables signing when only a subset of secrets or whitespace values are set', () => {
  const partial = {
    ...fullSecrets(),
    MAC_CERT_PWD: '   ',
    APPLE_API_ISSUER: '',
  };
  const result = resolveMacosSigning(partial);
  assert.equal(result.signingEnabled, false);
  assert.deepEqual(result.missingSecrets, ['MAC_CERT_PWD', 'APPLE_API_ISSUER']);
  assert.match(result.warningMessage, /MAC_CERT_PWD, APPLE_API_ISSUER/);
  assert.doesNotMatch(result.warningMessage, /MAC_CERT,/);
  assert.doesNotMatch(result.warningMessage, /APPLE_API_KEY_ID/);
});

test('resolve-macos-signing.cjs CLI writes GITHUB_OUTPUT and emits warning when unsigned', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'coco-macos-signing-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const scriptPath = path.join(__dirname, 'resolve-macos-signing.cjs');

  const unsignedOutput = path.join(dir, 'unsigned.out');
  const unsignedStdout = execFileSync(process.execPath, [scriptPath], {
    env: {
      PATH: process.env.PATH,
      GITHUB_OUTPUT: unsignedOutput,
      MAC_CERT: 'present-only-cert',
    },
    encoding: 'utf8',
  });
  assert.equal(
    fs.readFileSync(unsignedOutput, 'utf8'),
    'signing_enabled=false\n',
  );
  assert.match(unsignedStdout, /^::warning::/m);
  assert.match(
    unsignedStdout,
    /MAC_CERT_PWD, APPLE_API_KEY_P8, APPLE_API_KEY_ID, APPLE_API_ISSUER/,
  );

  const signedOutput = path.join(dir, 'signed.out');
  const signedStdout = execFileSync(process.execPath, [scriptPath], {
    env: {
      PATH: process.env.PATH,
      GITHUB_OUTPUT: signedOutput,
      ...fullSecrets(),
    },
    encoding: 'utf8',
  });
  assert.equal(
    fs.readFileSync(signedOutput, 'utf8'),
    'signing_enabled=true\n',
  );
  assert.doesNotMatch(signedStdout, /::warning::/);
  assert.match(signedStdout, /signed and notarized/i);
});

test('CI requires verification for the ad-hoc fallback and preserves notarized releases', () => {
  const repoRoot = path.resolve(__dirname, '../..');
  const packagePlatformYml = fs.readFileSync(
    path.join(repoRoot, '.github/workflows/_package-platform.yml'),
    'utf8',
  );
  const releaseYml = fs.readFileSync(
    path.join(repoRoot, '.github/workflows/release.yml'),
    'utf8',
  );

  assert.match(packagePlatformYml, /id:\s*macos_signing/);
  assert.match(
    packagePlatformYml,
    /node desktop\/scripts\/resolve-macos-signing\.cjs/,
  );
  assert.match(
    packagePlatformYml,
    /steps\.macos_signing\.outputs\.signing_enabled == 'true'/,
  );
  assert.match(
    packagePlatformYml,
    /steps\.macos_signing\.outputs\.signing_enabled != 'true'/,
  );
  assert.match(packagePlatformYml, /CSC_IDENTITY_AUTO_DISCOVERY:\s*"false"/);
  assert.match(packagePlatformYml, /-c\.mac\.sign=\.\/scripts\/sign-macos-adhoc\.cjs/);
  assert.doesNotMatch(packagePlatformYml, /-c\.mac\.(identity=null|forceCodeSigning=false)/);
  assert.match(packagePlatformYml, /-c\.mac\.notarize=false/);
  assert.doesNotMatch(
    packagePlatformYml,
    /Missing required GitHub Actions secrets/,
  );

  assert.match(
    releaseYml,
    /node --test desktop\/scripts\/resolve-macos-signing\.test\.cjs/,
  );
});
