import assert from 'node:assert/strict';
import test from 'node:test';
import {
  evaluateAutoTag,
  readAppManifestVersion,
} from './check-auto-tag.mjs';

test('tags the first stable release when no tags exist', () => {
  const result = evaluateAutoTag('0.2.0', []);
  assert.deepEqual(result, {
    shouldTag: true,
    version: '0.2.0',
    tag: 'v0.2.0',
    latestTag: null,
    reason: 'First stable release tag v0.2.0.',
  });
});

test('tags when manifest version is bumped above the latest stable tag', () => {
  const result = evaluateAutoTag('0.2.1', ['v0.2.0', 'v0.1.9', 'v0.3.0-beta']);
  assert.equal(result.shouldTag, true);
  assert.equal(result.tag, 'v0.2.1');
  assert.equal(result.latestTag, 'v0.2.0');
});

test('skips idempotently when the tag already exists', () => {
  const result = evaluateAutoTag('0.2.0', ['v0.2.0']);
  assert.equal(result.shouldTag, false);
  assert.match(result.reason, /already exists/);
});

test('skips when manifest version is lower than latest stable tag', () => {
  const result = evaluateAutoTag('0.2.1', ['v0.2.0', 'v0.2.5']);
  assert.equal(result.shouldTag, false);
  assert.match(result.reason, /not newer than latest stable tag v0\.2\.5/);
});

test('compares semver numerically rather than lexicographically', () => {
  const result = evaluateAutoTag('0.2.10', ['v0.2.9']);
  assert.equal(result.shouldTag, true);
  assert.equal(result.tag, 'v0.2.10');
});

test('rejects invalid or prefixed manifest versions', () => {
  for (const bad of ['', 'v0.2.0', '0.2', '0.2.0-rc.1', '01.2.3']) {
    assert.throws(() => evaluateAutoTag(bad, []), /valid stable semver/);
  }
});

test('reads a valid stable version from desktop/release/app/package.json', () => {
  const version = readAppManifestVersion();
  assert.match(version, /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/);
});
