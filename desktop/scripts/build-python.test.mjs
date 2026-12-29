import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import test from 'node:test';

const require = createRequire(import.meta.url);
const { resolveNativeBuildPolicy } = require('../.erb/scripts/build-python.js');

test('defaults to non-strict local builds outside CI', () => {
  assert.deepEqual(resolveNativeBuildPolicy({}), {
    requireNative: false,
    skipNative: false,
    forceRebuild: false,
  });
});

test('defaults to strict native requirement in CI and GitHub Actions', () => {
  assert.equal(resolveNativeBuildPolicy({ CI: 'true' }).requireNative, true);
  assert.equal(
    resolveNativeBuildPolicy({ GITHUB_ACTIONS: 'true' }).requireNative,
    true,
  );
});

test('allows explicit COCO_REQUIRE_NATIVE_ACCEL override', () => {
  assert.equal(
    resolveNativeBuildPolicy({ COCO_REQUIRE_NATIVE_ACCEL: '1' }).requireNative,
    true,
  );
  assert.equal(
    resolveNativeBuildPolicy({ CI: 'true', COCO_REQUIRE_NATIVE_ACCEL: '0' })
      .requireNative,
    false,
  );
});

test('rejects conflicting skip and require flags', () => {
  assert.throws(
    () =>
      resolveNativeBuildPolicy({
        CI: 'true',
        COCO_SKIP_NATIVE_ACCEL: '1',
      }),
    /Conflicting configuration/,
  );
  assert.throws(
    () =>
      resolveNativeBuildPolicy({
        COCO_REQUIRE_NATIVE_ACCEL: '1',
        COCO_SKIP_NATIVE_ACCEL: 'true',
      }),
    /Conflicting configuration/,
  );
});

test('supports local opt-out and force rebuild flags', () => {
  assert.deepEqual(
    resolveNativeBuildPolicy({
      COCO_SKIP_NATIVE_ACCEL: '1',
      COCO_REBUILD_NATIVE_ACCEL: '1',
    }),
    {
      requireNative: false,
      skipNative: true,
      forceRebuild: true,
    },
  );
});
