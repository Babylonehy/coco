const { test } = require('node:test');
const assert = require('node:assert/strict');
const {
  classifyReleaseTrigger,
  isTruthyInput,
  resolveReleaseTrigger,
  shouldRequireMainBranch,
} = require('./resolve-release-trigger.cjs');

test('isTruthyInput handles booleans and GitHub Actions env strings', () => {
  assert.equal(isTruthyInput(true), true);
  assert.equal(isTruthyInput('true'), true);
  assert.equal(isTruthyInput(' TRUE '), true);
  assert.equal(isTruthyInput(false), false);
  assert.equal(isTruthyInput('false'), false);
  assert.equal(isTruthyInput(''), false);
  assert.equal(isTruthyInput(undefined), false);
});

test('1. direct workflow_dispatch resolves via tags, requires release notes, and forbids existing tags', () => {
  const result = resolveReleaseTrigger({
    eventName: 'workflow_dispatch',
    refType: 'branch',
    refName: 'main',
    fromWorkflowCall: 'false',
    tagExists: 'false',
    requestedVersion: 'auto',
    tags: ['v0.2.0', 'v0.2.1'],
    baseVersion: '0.2.0',
  });

  assert.equal(result.trigger, 'workflow_dispatch');
  assert.equal(result.version, '0.2.2');
  assert.equal(result.current, '0.2.1');
  assert.equal(result.suggested, '0.2.2');
  assert.equal(result.requireReleaseNotes, true);
  assert.equal(result.expectExistingTag, false);
  assert.equal(
    shouldRequireMainBranch({
      eventName: 'workflow_dispatch',
      fromWorkflowCall: false,
      ref: 'refs/heads/main',
    }),
    false,
  );
  assert.equal(
    shouldRequireMainBranch({
      eventName: 'workflow_dispatch',
      fromWorkflowCall: false,
      ref: 'refs/heads/feature',
    }),
    true,
  );
});

test('1b. direct workflow_dispatch rejects versions that already have a tag', () => {
  assert.throws(
    () =>
      resolveReleaseTrigger({
        eventName: 'workflow_dispatch',
        refType: 'branch',
        refName: 'main',
        fromWorkflowCall: false,
        requestedVersion: '0.2.1',
        tags: ['v0.2.1'],
        baseVersion: '0.2.0',
      }),
    /higher than the latest stable tag/,
  );
});

test('2. direct push of a v* tag validates semver, expects existing tag, and allows auto-generated notes', () => {
  const result = resolveReleaseTrigger({
    eventName: 'push',
    refType: 'tag',
    refName: 'v0.2.3',
    fromWorkflowCall: 'false',
    tagExists: 'false',
    requestedVersion: '',
  });

  assert.equal(result.trigger, 'tag_push');
  assert.equal(result.version, '0.2.3');
  assert.equal(result.requireReleaseNotes, false);
  assert.equal(result.expectExistingTag, true);
  assert.deepEqual(result.summaryRows, [
    ['Trigger', 'push (v0.2.3)'],
    ['Building', '0.2.3'],
  ]);
});

test('2b. direct push rejects branch pushes, missing v prefix, and non-stable tags', () => {
  assert.throws(
    () =>
      resolveReleaseTrigger({
        eventName: 'push',
        refType: 'branch',
        refName: 'main',
        fromWorkflowCall: false,
      }),
    /must be a tag push/,
  );

  assert.throws(
    () =>
      resolveReleaseTrigger({
        eventName: 'push',
        refType: 'tag',
        refName: '0.2.3',
        fromWorkflowCall: false,
      }),
    /must start with "v"/,
  );

  assert.throws(
    () =>
      resolveReleaseTrigger({
        eventName: 'push',
        refType: 'tag',
        refName: 'v0.2.3-rc.1',
        fromWorkflowCall: false,
      }),
    /not a stable semver tag/,
  );
});

test('3. workflow_call from auto-tag.yml triggered by push to main uses caller version and respects tag_exists', () => {
  const result = resolveReleaseTrigger({
    eventName: 'push',
    refType: 'branch',
    refName: 'main',
    fromWorkflowCall: 'true',
    tagExists: 'true',
    requestedVersion: '0.2.3',
    tags: ['v0.2.3'],
    baseVersion: '0.2.3',
  });

  assert.equal(result.trigger, 'workflow_call');
  assert.equal(result.version, '0.2.3');
  assert.equal(result.requireReleaseNotes, false);
  assert.equal(result.expectExistingTag, true);
  assert.deepEqual(result.summaryRows, [
    ['Trigger', 'workflow_call'],
    ['Building', '0.2.3'],
  ]);
});

test('4. workflow_call from auto-tag.yml triggered by workflow_dispatch skips resolve-release-version and allows empty notes', () => {
  const result = resolveReleaseTrigger({
    eventName: 'workflow_dispatch',
    refType: 'branch',
    refName: 'main',
    fromWorkflowCall: 'true',
    tagExists: 'true',
    requestedVersion: '0.2.3',
    // Even if v0.2.3 already exists in tags (just created by check-and-tag),
    // workflow_call must not call resolve-release-version.cjs.
    tags: ['v0.2.3'],
    baseVersion: '0.2.3',
  });

  assert.equal(result.trigger, 'workflow_call');
  assert.equal(result.version, '0.2.3');
  assert.equal(result.requireReleaseNotes, false);
  assert.equal(result.expectExistingTag, true);
  assert.equal(
    shouldRequireMainBranch({
      eventName: 'workflow_dispatch',
      fromWorkflowCall: true,
      ref: 'refs/heads/some-other-branch',
    }),
    false,
  );
});

test('workflow_call with tag_exists=false sets expectExistingTag to false', () => {
  const result = resolveReleaseTrigger({
    eventName: 'workflow_dispatch',
    refType: 'branch',
    refName: 'main',
    fromWorkflowCall: true,
    tagExists: false,
    requestedVersion: '0.3.0',
  });

  assert.equal(result.trigger, 'workflow_call');
  assert.equal(result.version, '0.3.0');
  assert.equal(result.requireReleaseNotes, false);
  assert.equal(result.expectExistingTag, false);
});

test('workflow_call rejects invalid or v-prefixed versions', () => {
  for (const bad of ['', 'auto', 'v0.2.3', '0.2.3-beta.1']) {
    assert.throws(
      () =>
        resolveReleaseTrigger({
          eventName: 'workflow_dispatch',
          fromWorkflowCall: true,
          requestedVersion: bad,
        }),
      /must be a stable semver/,
    );
  }
});

test('classifyReleaseTrigger rejects unsupported events', () => {
  assert.throws(
    () =>
      classifyReleaseTrigger({
        eventName: 'pull_request',
        refType: 'branch',
        fromWorkflowCall: false,
      }),
    /Unsupported release trigger event/,
  );
});
