const assert = require('node:assert/strict');
const { test } = require('node:test');
const { FIXED_ID, SERVICES, fixedIdForInstall, requirement } = require('./fixed-signing.cjs');
const { checkPrevious } = require('./package-fixed.cjs');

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
