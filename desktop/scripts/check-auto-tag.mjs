import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const STABLE_SEMVER = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;

export function compareSemver(a, b) {
  const left = a.split('.').map(BigInt);
  const right = b.split('.').map(BigInt);
  for (let i = 0; i < 3; i += 1) {
    if (left[i] !== right[i]) return left[i] > right[i] ? 1 : -1;
  }
  return 0;
}

/**
 * Determine whether the manifest version should be automatically tagged.
 *
 * Returns `{ shouldTag, version, tag, latestTag, reason }`.
 * Safe and idempotent: never re-tags an existing version and never tags a
 * version that is older than or equal to the latest stable `v*` tag.
 */
export function evaluateAutoTag(manifestVersion, existingTags) {
  const version = String(manifestVersion ?? '').trim();
  if (!STABLE_SEMVER.test(version)) {
    throw new Error(
      `Manifest version "${version}" is not a valid stable semver (expected X.Y.Z without leading v).`,
    );
  }

  const tag = `v${version}`;
  const tagSet = new Set(existingTags);
  const stableVersions = existingTags
    .filter((name) => /^v/.test(name))
    .map((name) => name.slice(1))
    .filter((candidate) => STABLE_SEMVER.test(candidate))
    .sort(compareSemver);

  const latestVersion = stableVersions.at(-1) || null;
  const latestTag = latestVersion ? `v${latestVersion}` : null;

  if (tagSet.has(tag)) {
    return {
      shouldTag: false,
      version,
      tag,
      latestTag,
      reason: `Tag ${tag} already exists.`,
    };
  }

  if (latestVersion && compareSemver(version, latestVersion) <= 0) {
    return {
      shouldTag: false,
      version,
      tag,
      latestTag,
      reason: `Manifest version ${version} is not newer than latest stable tag ${latestTag}.`,
    };
  }

  return {
    shouldTag: true,
    version,
    tag,
    latestTag,
    reason: latestTag
      ? `Version bumped from ${latestTag} to ${tag}.`
      : `First stable release tag ${tag}.`,
  };
}

export function readAppManifestVersion(
  manifestPath = path.resolve('desktop/release/app/package.json'),
) {
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  return manifest.version;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const manifestPath = process.argv[2]
    ? path.resolve(process.argv[2])
    : path.resolve('desktop/release/app/package.json');
  const existingTags = process.argv.slice(3);
  const version = readAppManifestVersion(manifestPath);
  const result = evaluateAutoTag(version, existingTags);
  process.stdout.write(`${JSON.stringify(result)}\n`);
}
