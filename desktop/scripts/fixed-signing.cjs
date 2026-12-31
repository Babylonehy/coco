const { execFileSync } = require('node:child_process');
const { X509Certificate } = require('node:crypto');
const { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } = require('node:fs');
const { homedir, tmpdir } = require('node:os');
const path = require('node:path');

const FIXED_ID = 'local.glance.coco.fixed';

// Preserve an existing local installation's namespace without publishing it.
function isFixedId(id) {
  return typeof id === 'string' && /^local\.[a-zA-Z0-9-]+\.coco\.fixed$/.test(id);
}

function fixedIdForInstall(installedId = FIXED_ID) {
  if (!isFixedId(installedId)) throw new Error('Unexpected local Coco bundle identifier.');
  return installedId;
}
const NAME = 'Coco Fixed Build Signing';
const SERVICES = [
  'sensing-server', 'tutor-server', 'personalization-worker',
  'wake-word-worker', 'screen-history-worker', 'screen-capture-worker',
];

function findSigner(keychain = path.join(homedir(), 'Library/Keychains/Coco-Fixed-Signing.keychain-db')) {
  if (!existsSync(keychain)) throw new Error('Missing dedicated Coco Fixed signing keychain. No fallback.');
  const pem = execFileSync('/usr/bin/security', [
    'find-certificate', '-a', '-c', NAME, '-p', keychain,
  ], { encoding: 'utf8' });
  const matches = (pem.match(/-----BEGIN CERTIFICATE-----[\s\S]*?-----END CERTIFICATE-----/g) ?? [])
    .map((cert) => new X509Certificate(cert))
    .filter((cert) => cert.subject === 'CN=' + NAME);
  if (matches.length !== 1) throw new Error('Expected one ' + NAME + ' in the dedicated signing keychain. No fallback.');
  const [cert] = matches;
  const now = Date.now();
  if (cert.ca || !cert.keyUsage?.includes('1.3.6.1.5.5.7.3.3') ||
      !(Date.parse(cert.validFrom) <= now && now < Date.parse(cert.validTo))) {
    throw new Error('Missing code signing usage or invalid certificate lifetime.');
  }
  // codesign selects identities and represents a leaf in its DR by SHA-1.
  // Separately check the full embedded leaf against the keychain by SHA-256.
  return { keychain, hash: cert.fingerprint.replaceAll(':', ''), sha256: cert.fingerprint256 };
}

function requirement(id, signer) {
  if (!/^[A-Za-z0-9.-]+$/.test(id) || !/^[0-9a-f]{40}$/i.test(signer.hash)) {
    throw new Error('Invalid code identifier or signing identity.');
  }
  return 'identifier "' + id + '" and certificate leaf = H"' + signer.hash.toLowerCase() + '"';
}

function readRequirement(file) {
  return execFileSync('/usr/bin/codesign', ['-d', '-r-', file], {
    encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'],
  }).trim().replace(/^designated => /, '');
}

function verifyTarget(file, id, signer, deep = false) {
  const expected = requirement(id, signer);
  execFileSync('/usr/bin/codesign', [
    '--verify', '--strict', ...(deep ? ['--deep'] : []), '-R', '=' + expected, file,
  ]);
  const temp = mkdtempSync(path.join(tmpdir(), 'coco-leaf-'));
  try {
    const prefix = path.join(temp, 'cert');
    execFileSync('/usr/bin/codesign', ['-d', '--extract-certificates=' + prefix, file], {
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    const leaf = new X509Certificate(readFileSync(prefix + '0'));
    if (leaf.fingerprint256 !== signer.sha256 || readRequirement(file) !== expected) {
      throw new Error('Unexpected certificate or designated requirement for ' + file);
    }
  } finally {
    rmSync(temp, { recursive: true });
  }
}

function verifyFixed(app, signer, fixedId = FIXED_ID) {
  fixedIdForInstall(fixedId);
  const resources = path.join(app, 'Contents', 'Resources');
  verifyTarget(app, fixedId, signer, true);
  if (readFileSync(path.join(resources, 'coco-fixed-local'), 'utf8').trim() !== fixedId ||
      existsSync(path.join(resources, 'app-update.yml'))) {
    throw new Error('Unexpected update channel for coco Fixed.');
  }
  for (const name of SERVICES) {
    verifyTarget(path.join(resources, 'service-dist', 'coco-services', name),
      fixedId + '.' + name, signer);
  }
  const frameworks = path.join(app, 'Contents', 'Frameworks');
  for (const name of readdirSync(frameworks).filter((item) => item.endsWith('.app'))) {
    const helper = path.join(frameworks, name);
    const id = execFileSync('/usr/bin/plutil', ['-extract', 'CFBundleIdentifier', 'raw',
      '-o', '-', path.join(helper, 'Contents', 'Info.plist')], { encoding: 'utf8' }).trim();
    if (!id.startsWith(fixedId + '.')) throw new Error('Unexpected helper identifier ' + id);
    verifyTarget(helper, id, signer);
  }
}

module.exports = { FIXED_ID, SERVICES, isFixedId, fixedIdForInstall, findSigner, requirement, readRequirement, verifyFixed };
