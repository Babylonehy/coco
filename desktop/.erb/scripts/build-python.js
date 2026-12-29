const { spawnSync } = require('child_process');
const path = require('path');
const fs = require('fs');

const projectRoot = path.resolve(__dirname, '../../../');
const packagingScriptsDir = path.join(projectRoot, 'scripts', 'packaging');
const servicesSpec = path.join(packagingScriptsDir, 'coco_services.spec');
const serviceDistRoot = path.join(projectRoot, 'desktop', 'service-dist');
const workPath = path.join(projectRoot, 'build', 'pyinstaller-services');
const nativeCrateDir = path.join(projectRoot, 'lib', 'sensing', 'native');

function isTruthy(value) {
  return ['1', 'true', 'yes'].includes(String(value || '').toLowerCase());
}

function isFalsy(value) {
  return ['0', 'false', 'no'].includes(String(value || '').toLowerCase());
}

function resolveNativeBuildPolicy(env = process.env) {
  const skipNative = isTruthy(env.COCO_SKIP_NATIVE_ACCEL);
  const explicitRequire = env.COCO_REQUIRE_NATIVE_ACCEL;
  let requireNative;
  if (explicitRequire !== undefined && String(explicitRequire).trim() !== '') {
    requireNative = isTruthy(explicitRequire);
  } else {
    requireNative = isTruthy(env.CI) || isTruthy(env.GITHUB_ACTIONS);
  }
  if (skipNative && requireNative) {
    throw new Error(
      'Conflicting configuration: COCO_SKIP_NATIVE_ACCEL cannot be enabled when native acceleration is required (COCO_REQUIRE_NATIVE_ACCEL or CI).',
    );
  }
  const forceRebuild = isTruthy(env.COCO_REBUILD_NATIVE_ACCEL);
  return { requireNative, skipNative, forceRebuild };
}

function hasVenvPython(root = projectRoot) {
  const unixPython = path.join(root, '.venv', 'bin', 'python');
  const winPython = path.join(root, '.venv', 'Scripts', 'python.exe');
  return fs.existsSync(unixPython) || fs.existsSync(winPython);
}

function isNativeAccelInstalled(root = projectRoot) {
  const check = spawnSync(
    'uv',
    [
      'run',
      '--no-sync',
      'python',
      '-c',
      'import _sensing_native, sensing.native_accel as na; assert na.HAS_NATIVE_ACCEL',
    ],
    {
      cwd: root,
      stdio: 'pipe',
      shell: false,
    },
  );
  return !check.error && check.status === 0;
}

function isCargoAvailable() {
  const check = spawnSync('cargo', ['--version'], {
    stdio: 'pipe',
    shell: false,
  });
  return !check.error && check.status === 0;
}

function ensureNativeExtension(env = process.env) {
  const { requireNative, skipNative, forceRebuild } =
    resolveNativeBuildPolicy(env);

  if (skipNative) {
    console.log(
      '⚠️  Skipping Rust native extension (_sensing_native) because COCO_SKIP_NATIVE_ACCEL is set.',
    );
    return { installed: false, requireNative };
  }

  if (!fs.existsSync(path.join(nativeCrateDir, 'Cargo.toml'))) {
    const message = `Rust native crate not found at ${nativeCrateDir}`;
    if (requireNative) {
      throw new Error(message);
    }
    console.warn(`⚠️  ${message}; falling back to pure Python.`);
    return { installed: false, requireNative };
  }

  if (!forceRebuild && isNativeAccelInstalled(projectRoot)) {
    console.log(
      '🦀 Native accelerator (_sensing_native) is already installed in .venv.',
    );
    return { installed: true, requireNative };
  }

  if (!isCargoAvailable()) {
    const message =
      'Rust toolchain (cargo) not found; cannot build _sensing_native.';
    if (requireNative) {
      throw new Error(
        `${message} Install Rust (rustup) or build _sensing_native before packaging.`,
      );
    }
    console.warn(
      `⚠️  ${message} Continuing with pure-Python fallback (set COCO_REQUIRE_NATIVE_ACCEL=1 to fail instead).`,
    );
    return { installed: false, requireNative };
  }

  console.log(
    `\n🦀 Building and installing Rust native extension (_sensing_native) from ${nativeCrateDir}...`,
  );
  const installArgs = [
    'pip',
    'install',
    '--no-deps',
    '--force-reinstall',
    nativeCrateDir,
  ];
  const buildResult = spawnSync('uv', installArgs, {
    cwd: projectRoot,
    env,
    stdio: 'inherit',
    shell: false,
  });

  if (buildResult.error || buildResult.status !== 0) {
    const detail = buildResult.error
      ? buildResult.error.message
      : `exit code ${buildResult.status}`;
    const message = `Failed to build/install _sensing_native (${detail}).`;
    if (requireNative) {
      throw new Error(message);
    }
    console.warn(
      `⚠️  ${message} Continuing with pure-Python fallback (set COCO_REQUIRE_NATIVE_ACCEL=1 to fail instead).`,
    );
    return { installed: false, requireNative };
  }

  if (!isNativeAccelInstalled(projectRoot)) {
    const message =
      '_sensing_native installation finished, but importing _sensing_native failed.';
    if (requireNative) {
      throw new Error(message);
    }
    console.warn(`⚠️  ${message} Continuing with pure-Python fallback.`);
    return { installed: false, requireNative };
  }

  console.log('✅ Rust native extension (_sensing_native) installed.');
  return { installed: true, requireNative };
}

function main() {
  console.log(`🐍 Building Python services...`);

  if (!fs.existsSync(servicesSpec)) {
    console.error(`❌ Shared services spec not found: ${servicesSpec}`);
    process.exit(1);
  }

  if (!hasVenvPython(projectRoot)) {
    console.log('📦 Python virtual environment not found; running uv sync...');
    const syncResult = spawnSync('uv', ['sync', '--locked', '--group', 'dev'], {
      cwd: projectRoot,
      stdio: 'inherit',
      shell: false,
    });
    if (syncResult.error || syncResult.status !== 0) {
      console.error('❌ Failed to sync Python dependencies with uv.');
      process.exit(syncResult.status || 1);
    }
  }

  let nativeStatus;
  try {
    nativeStatus = ensureNativeExtension(process.env);
  } catch (error) {
    console.error(`❌ ${error.message}`);
    process.exit(1);
  }

  // Remove outputs from the old two-bundle layout so extraResources cannot ship
  // both the legacy runtimes and the new shared runtime.
  ['sensing-server', 'tutor-server', 'coco-services'].forEach((directory) => {
    fs.rmSync(path.join(serviceDistRoot, directory), {
      recursive: true,
      force: true,
    });
  });

  console.log(`\n📦 Building shared sensing and tutor runtime...`);
  console.log(`   Spec: ${servicesSpec}`);
  const pyInstallerEnv = {
    ...process.env,
    ...(nativeStatus.requireNative ? { COCO_REQUIRE_NATIVE_ACCEL: '1' } : {}),
  };
  const result = spawnSync(
    'uv',
    [
      'run',
      '--no-sync',
      'python',
      '-m',
      'PyInstaller',
      servicesSpec,
      `--distpath=${serviceDistRoot}`,
      `--workpath=${workPath}`,
      '--noconfirm',
      '--clean',
    ],
    {
      cwd: projectRoot,
      env: pyInstallerEnv,
      stdio: 'inherit',
      shell: false,
    },
  );

  if (result.error) {
    console.error(
      '❌ Shared Python services build failed to start:',
      result.error,
    );
    process.exit(1);
  }

  if (result.status !== 0) {
    console.error(
      `❌ Shared Python services build exited with code ${result.status}`,
    );
    process.exit(result.status || 1);
  }

  console.log('\n✨ Python services build step completed.');
}

module.exports = {
  resolveNativeBuildPolicy,
  isTruthy,
  isFalsy,
};

if (require.main === module) {
  main();
}
