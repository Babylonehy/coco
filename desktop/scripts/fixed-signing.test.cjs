const assert = require('node:assert/strict');
const { existsSync, mkdirSync, mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const { FIXED_ID, SERVICES, fixedIdForInstall, requirement } = require('./fixed-signing.cjs');
const { checkPrevious, replaceApp, resolveInstallPaths } = require('./package-fixed.cjs');

const signer = { hash: 'A1'.repeat(20) };
const oldHash = '12'.repeat(20);
const old = '# designated => cdhash H"' + oldHash + '"';
const trusted = requirement(FIXED_ID, signer);

test('Fixed updates pin the exact certificate and bundle ID without embedding build hashes', () => {
  assert.equal(trusted, 'identifier "local.glance.coco.fixed" and certificate leaf = H"' +
    signer.hash.toLowerCase() + '"');
  checkPrevious(trusted, signer);
  assert.throws(() => checkPrevious(old, signer));
  assert.throws(() => checkPrevious(trusted, { hash: '21'.repeat(20) }));
  assert.throws(() => checkPrevious(requirement('com.other.app', signer), signer));
  assert.throws(() => checkPrevious(trusted + ' or true', signer));
  assert.throws(() => checkPrevious('', signer));
});

test('new installs use Glance and existing local installs keep their own exact identity', () => {
  assert.equal(fixedIdForInstall(), 'local.glance.coco.fixed');
  const legacy = fixedIdForInstall('local.example.coco.fixed');
  assert.equal(legacy, 'local.example.coco.fixed');
  checkPrevious(requirement(legacy, signer), signer, undefined, legacy);
  assert.throws(() => checkPrevious(trusted, signer, undefined, legacy));
  assert.throws(() => fixedIdForInstall('io.github.collaborative-agents.coco'));
  assert.throws(() => fixedIdForInstall('local.glance.coco.fixed.helper'));
  assert.throws(() => fixedIdForInstall(''));
});

test('selects a legacy installation for rename and refuses ambiguous installs', (t) => {
  const directory = mkdtempSync(path.join(tmpdir(), 'coco-glance-paths-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));

  const legacy = path.join(directory, 'coco Fixed.app');
  const destination = path.join(directory, 'Coco Glance.app');
  assert.deepEqual(resolveInstallPaths(directory), { installed: undefined, destination });
  mkdirSync(legacy);
  assert.deepEqual(resolveInstallPaths(directory), { installed: legacy, destination });
  mkdirSync(destination);
  assert.throws(() => resolveInstallPaths(directory), /Both Coco Glance\.app and coco Fixed\.app are present/);
  rmSync(legacy, { recursive: true });
  assert.deepEqual(resolveInstallPaths(directory), { installed: destination, destination });
});

test('a failed rename activation restores the prior app and lets the candidate be retried', (t) => {
  const directory = mkdtempSync(path.join(tmpdir(), 'coco-glance-update-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));

  const legacy = path.join(directory, 'coco Fixed.app');
  const candidate = path.join(directory, 'candidate.app');
  const backup = path.join(directory, 'previous.bundle-backup');
  mkdirSync(path.join(legacy, 'old'), { recursive: true });
  mkdirSync(path.join(candidate, 'new'), { recursive: true });
  const paths = resolveInstallPaths(directory);
  const registered = [];
  const verify = (file) => assert.ok(existsSync(path.join(file, 'new')));
  const rejectNewRegistration = (file) => {
    registered.push(file);
    if (file === paths.destination) throw new Error('registration failed');
  };

  assert.throws(() => replaceApp(candidate, backup, paths, verify, rejectNewRegistration), /registration failed/);
  assert.deepEqual(registered, [paths.destination, legacy]);
  assert.ok(existsSync(path.join(legacy, 'old')));
  assert.ok(existsSync(path.join(candidate, 'new')));
  assert.equal(existsSync(paths.destination), false);
  assert.equal(existsSync(backup), false);

  replaceApp(candidate, backup, paths, verify, (file) => registered.push(file));
  assert.equal(registered.at(-1), paths.destination);
  assert.ok(existsSync(path.join(paths.destination, 'new')));
  assert.ok(existsSync(path.join(backup, 'old')));
  assert.equal(existsSync(legacy), false);
});

test('migration is allowed only for the exact old ad-hoc build', () => {
  checkPrevious(old, signer, oldHash);
  assert.throws(() => checkPrevious(old, signer, '34'.repeat(20)));
  assert.throws(() => checkPrevious(trusted, signer, oldHash));
  assert.throws(() => checkPrevious(old, signer, ''));
});

test('services have distinct fixed identities and invalid input is rejected', () => {
  assert.equal(new Set(SERVICES.map((name) => requirement(FIXED_ID + '.' + name, signer))).size, 6);
  assert.throws(() => requirement('x" or true', signer));
  assert.throws(() => requirement(FIXED_ID, { hash: '-' }));
});
