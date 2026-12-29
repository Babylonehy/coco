const resolveReleaseVersion = require('./resolve-release-version.cjs');

const STABLE_SEMVER = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;

function isTruthyInput(value) {
  if (typeof value === 'boolean') return value;
  if (typeof value === 'string') return value.trim().toLowerCase() === 'true';
  return false;
}

/**
 * Determine whether the direct `workflow_dispatch` main-branch gate should fail.
 *
 * Inside a reusable workflow invoked via `workflow_call`, `github.event_name` is
 * the caller's event name (for example `workflow_dispatch` or `push`), so only
 * non-`workflow_call` `workflow_dispatch` runs require `refs/heads/main`.
 */
function shouldRequireMainBranch({ eventName, fromWorkflowCall = false, ref = '' }) {
  return (
    !isTruthyInput(fromWorkflowCall) &&
    eventName === 'workflow_dispatch' &&
    ref !== 'refs/heads/main'
  );
}

/**
 * Classify how `.github/workflows/release.yml` was triggered.
 *
 * Returns one of: `'workflow_call'`, `'tag_push'`, or `'workflow_dispatch'`.
 */
function classifyReleaseTrigger({ eventName, refType = '', fromWorkflowCall = false }) {
  if (isTruthyInput(fromWorkflowCall)) {
    return 'workflow_call';
  }

  if (eventName === 'push') {
    if (refType !== 'tag') {
      throw new Error(
        `Push trigger must be a tag push (got ref_type "${refType || '(empty)'}").`,
      );
    }
    return 'tag_push';
  }

  if (eventName === 'workflow_dispatch') {
    return 'workflow_dispatch';
  }

  throw new Error(`Unsupported release trigger event "${eventName || '(empty)'}".`);
}

/**
 * Resolve release version and trigger-specific policy flags for `.github/workflows/release.yml`.
 */
function resolveReleaseTrigger({
  eventName,
  refType = '',
  refName = '',
  fromWorkflowCall = false,
  tagExists = false,
  requestedVersion = '',
  tags = [],
  baseVersion,
}) {
  const trigger = classifyReleaseTrigger({ eventName, refType, fromWorkflowCall });

  if (trigger === 'workflow_call') {
    const version = String(requestedVersion ?? '').trim();
    if (!STABLE_SEMVER.test(version)) {
      throw new Error(
        `workflow_call version "${version}" must be a stable semver (X.Y.Z without v).`,
      );
    }
    return {
      trigger,
      version,
      requireReleaseNotes: false,
      expectExistingTag: isTruthyInput(tagExists),
      logMessage: `workflow_call trigger (caller event: ${eventName || 'unknown'}): building ${version}`,
      summaryRows: [
        ['Trigger', 'workflow_call'],
        ['Building', version],
      ],
    };
  }

  if (trigger === 'tag_push') {
    const normalizedRefName = String(refName ?? '');
    if (!normalizedRefName.startsWith('v')) {
      throw new Error(`Tag push "${normalizedRefName}" must start with "v".`);
    }
    const version = normalizedRefName.slice(1);
    if (!STABLE_SEMVER.test(version)) {
      throw new Error(
        `Tag "${normalizedRefName}" is not a stable semver tag (expected vX.Y.Z).`,
      );
    }
    return {
      trigger,
      version,
      requireReleaseNotes: false,
      expectExistingTag: true,
      logMessage: `Tag push trigger: building ${version} from ${normalizedRefName}`,
      summaryRows: [
        ['Trigger', `push (${normalizedRefName})`],
        ['Building', version],
      ],
    };
  }

  const result = resolveReleaseVersion(requestedVersion, tags, baseVersion);
  return {
    trigger,
    version: result.version,
    current: result.current,
    suggested: result.suggested,
    requireReleaseNotes: true,
    expectExistingTag: false,
    logMessage: `Latest stable tag: ${result.current || '(none)'}; building: ${result.version}`,
    summaryRows: [
      ['Latest stable tag', result.current || '(none)'],
      ['Suggested next version', result.suggested],
      ['Building', result.version],
    ],
  };
}

module.exports = {
  classifyReleaseTrigger,
  isTruthyInput,
  resolveReleaseTrigger,
  shouldRequireMainBranch,
};
