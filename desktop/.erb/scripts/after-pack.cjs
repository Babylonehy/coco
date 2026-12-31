const fs = require('node:fs/promises');
const path = require('node:path');
const YAML = require('yaml');
const { isFixedId } = require('../../scripts/fixed-signing.cjs');
const buildSuggestionBackdrop = require('../../scripts/build-suggestion-backdrop.cjs');

// CI signs a --dir build and creates installers from it after notarization.
// electron-builder skips app-update.yml for --dir, so write it before signing.
module.exports = async function afterPack(context) {
  if (context.electronPlatformName !== 'darwin') return;
  const { id } = context.packager.appInfo;
  const resources = context.packager.getResourcesDir(context.appOutDir);
  if (process.platform === 'darwin') buildSuggestionBackdrop(resources);
  if (isFixedId(id)) {
    await fs.writeFile(path.join(resources, 'coco-fixed-local'), id + '\n');
    return;
  }
  const { publish } = context.packager.config;
  if (publish?.provider !== 'github') return;
  await fs.writeFile(path.join(resources, 'app-update.yml'), YAML.stringify({
    provider: 'github',
    owner: publish.owner,
    repo: publish.repo,
    updaterCacheDirName: context.packager.appInfo.updaterCacheDirName,
  }));
};
