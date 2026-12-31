const { execFileSync } = require('node:child_process');
const { existsSync, lstatSync, mkdirSync, mkdtempSync, renameSync } = require('node:fs');
const path = require('node:path');
const { FIXED_ID, fixedIdForInstall, findSigner, readRequirement, requirement, verifyFixed } = require('./fixed-signing.cjs');

const desktop = path.resolve(__dirname, '..');
const outputs = path.resolve(desktop, '../..');
const productName = 'Coco Glance';
const appName = `${productName}.app`;
const staging = path.resolve(outputs, '../work/coco-fixed.noindex');
const register = '/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister';

function resolveInstallPaths(directory, exists = existsSync) {
  const destination = path.join(directory, appName);
  const legacy = path.join(directory, 'coco Fixed.app');
  const candidates = [destination, legacy].filter((file) => exists(file));
  if (candidates.length > 1) {
    throw new Error('Both Coco Glance.app and coco Fixed.app are present. Move one out of the install directory before updating.');
  }
  return { installed: candidates[0], destination };
}

function info(installed, key) {
  return execFileSync('/usr/bin/plutil', ['-extract', key, 'raw', '-o', '-',
    path.join(installed, 'Contents/Info.plist')], { encoding: 'utf8' }).trim();
}

function build(signer, fixedId, installed) {
  const version = process.env.COCO_FIXED_VERSION ||
    (installed ? info(installed, 'CFBundleShortVersionString') : '');
  const buildNumber = process.env.COCO_FIXED_BUILD || String(Math.floor(Date.now() / 1000));
  if (!/^\d+\.\d+\.\d+$/.test(version) || !/^\d+$/.test(buildNumber)) {
    throw new Error('Expected a numeric x.y.z version and an integer build number.');
  }
  const out = mkdtempSync(path.join(staging, 'build-'));
  execFileSync(path.join(desktop, 'node_modules/.bin/electron-builder'), [
    'build', '--mac', '--arm64', '--dir', '--publish', 'never',
    '-c.electronDist=node_modules/electron/dist',
    '-c.extraMetadata.version=' + version, '-c.buildVersion=' + buildNumber,
    '-c.appId=' + fixedId, '-c.mac.extendInfo.CFBundleDisplayName=' + productName,
    '-c.mac.sign=./scripts/sign-macos-adhoc.cjs', '-c.mac.notarize=false',
    '-c.directories.output=' + out,
  ], { cwd: desktop, env: { ...process.env, CSC_IDENTITY_AUTO_DISCOVERY: 'false' }, stdio: 'inherit' });
  const file = path.join(out, 'mac-arm64', appName);
  verifyFixed(file, signer, fixedId);
  console.log('Verified build', buildNumber, file);
  return file;
}

function checkPrevious(current, signer, migrationHash, fixedId = FIXED_ID) {
  if (migrationHash !== undefined) {
    if (!/^[0-9a-f]{40}$/.test(migrationHash) ||
        current !== '# designated => cdhash H"' + migrationHash + '"') {
      throw new Error('The previous app does not match the specified ad-hoc build.');
    }
    return;
  }
  if (current !== requirement(fixedId, signer)) {
    throw new Error('Different signing identity. Refusing to replace the installed Coco app.');
  }
}

function replaceApp(candidate, backup, { installed, destination }, verify, registerApp) {
  let moved = false;
  let complete = false;
  renameSync(installed, backup);
  try {
    renameSync(candidate, destination);
    moved = true;
    verify(destination);
    registerApp(destination);
    complete = true;
  } finally {
    if (!complete) {
      if (moved) renameSync(destination, candidate);
      renameSync(backup, installed);
      registerApp(installed);
    }
  }
}

function install(candidate, signer, migrationHash, fixedId, installPaths) {
  const { installed, destination } = installPaths;
  if (!lstatSync(candidate).isDirectory() || !lstatSync(installed).isDirectory() ||
      candidate === installed || candidate === destination ||
      info(installed, 'CFBundleIdentifier') !== fixedId) {
    throw new Error('Expected distinct local app bundles and the original Fixed app ID.');
  }
  const current = readRequirement(installed);
  checkPrevious(current, signer, migrationHash, fixedId);
  verifyFixed(candidate, signer, fixedId);
  if (migrationHash === undefined) {
    verifyFixed(installed, signer, fixedId);
    for (const [first, second] of [[installed, candidate], [candidate, installed]]) {
      execFileSync('/usr/bin/codesign', ['--verify', '--strict', '-R', '=' + readRequirement(first), second]);
    }
  } else {
    execFileSync('/usr/bin/codesign', ['--verify', '--deep', '--strict', '-R',
      '=identifier "' + fixedId + '" and cdhash H"' + migrationHash + '"', installed]);
  }

  const running = execFileSync('/bin/ps', ['-A', '-ww', '-o', 'comm='], { encoding: 'utf8' });
  if (running.split('\n').some((line) => line.trim().startsWith(installed + '/'))) {
    throw new Error('Quit the installed Coco app first. Staged build remains at ' + candidate);
  }
  const backup = path.join(mkdtempSync(path.join(staging, 'rollback-')), 'previous.bundle-backup');
  replaceApp(candidate, backup, installPaths,
    (file) => verifyFixed(file, signer, fixedId),
    (file) => execFileSync(register, ['-f', file]));
  console.log('Installed', destination, 'Backup', backup);
}

function main([action = '--build', input, oldHash, ...extra]) {
  if (process.platform !== 'darwin' || process.arch !== 'arm64') {
    throw new Error('This local workflow is for Apple silicon Macs.');
  }
  const commands = { '--build': 0, '--update': 0, '--verify': 1, '--install': 1, '--migrate': 2 };
  if (extra.length || commands[action] !== [input, oldHash].filter(Boolean).length) {
    throw new Error('Expected --build, --update, --verify APP, --install APP or --migrate APP OLD_CDHASH.');
  }
  const installPaths = resolveInstallPaths(outputs);
  const { installed } = installPaths;
  if (!installed && ['--update', '--install', '--migrate'].includes(action)) {
    throw new Error('No installed Coco app found. Build an app with COCO_FIXED_VERSION set, then place it next to the repository.');
  }
  const signer = findSigner();
  const fixedId = fixedIdForInstall(installed ? info(installed, 'CFBundleIdentifier') : undefined);
  if (action === '--verify') return verifyFixed(path.resolve(input), signer, fixedId);
  if (action === '--update') checkPrevious(readRequirement(installed), signer, undefined, fixedId);
  mkdirSync(staging, { recursive: true });
  const candidate = input ? path.resolve(input) : build(signer, fixedId, installed);
  if (action !== '--build') install(candidate, signer, oldHash, fixedId, installPaths);
}

if (require.main === module) main(process.argv.slice(2));
module.exports = { checkPrevious, replaceApp, resolveInstallPaths };
