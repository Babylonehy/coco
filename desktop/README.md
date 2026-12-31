## `desktop`

The Electron + React shell that hosts Coco's avatar, chat, and onboarding UI. It spawns the Python backend services (`sensing` and `proactive_tutor`) as child processes and communicates with them over local HTTP.

### Local agent execution

Chat runs through the bundled pi harness. It can read, edit, and write files and
run commands in the conversation's selected working folder. The folder is a
working directory, not a sandbox. Tool activity, interactive questions, Stop,
context inspection, screenshots, and voice input are available in the chat.

Models and provider credentials are configured locally in onboarding or Settings.
The pi runtime calls the local tutor service through an authenticated loopback
bridge; that service uses the configured model providers and Coco tools. There is
no hosted Coco login, gateway, training panel, or automatic personalization worker.
The editable memory in Settings remains user-authored and local.

Each conversation retains its folder and pi session history and owns an independent
runtime. Multiple conversations can run concurrently; only a second run in the same
conversation is blocked. Stop and question answers target a specific request.
Main persists live replies so switching conversations or closing the chat window
does not discard work. History marks active conversations as “Working…”.

The local bridge isolates each conversation's model, history, and tools using an
`X-Coco-Session` header. Native Pi login remains an alternative direct-provider
path, including when the Python service is unavailable. Changing global provider
credentials or restarting services requires waiting for active runs; selecting a
model or folder for an idle conversation does not stop other conversations.

Sleep pauses screen understanding and wake-word capture while manual chat and background
agent runs continue. Waking restarts screen understanding without resetting tutor context.
The avatar shows brief progress/completion reminders when chat is out of view.
Its bubble, menu, and Activity panel use separate windows so opening them does not
resize or move the pet. Chat uses normal window stacking with an optional pin.

The composer accepts local file references through Attach files or drag-and-drop.
Screen observations are separately inspectable/removable context, and suggestions
can be continued in chat or executed with Run with Coco. Screenshot annotation
and the standalone model/profile settings remain available.

The native ESM runtime and SDK dependencies live under `release/app/agent` and
`release/app/node_modules`; packaging must include `agent/**`. After changing
agent dependencies, install them with `npm --prefix release/app ci` from this
directory. Validate with `npm run typecheck`, `npm test -- --runInBand`,
`npm run test:agent`, and `npm run build`. The agent integration test uses a local
mock HTTP server and does not call a real model.

### MCP connections

Open **Settings → Connections** to add, enable, disable, remove, test, or sign in to MCP servers. Coco supports local stdio executables and remote Streamable HTTP servers. Add a connection with the form or paste an `mcpServers` JSON object into the configuration editor, then click **Save connections**.


### Folder structure

```
desktop/
├── src/
│   ├── main/                          # Electron main process
│   │   ├── main.ts                    # Window lifecycle, IPC handlers, service orchestration
│   │   ├── preload.ts                 # contextBridge — exposes a typed IPC API to the renderer
│   │   ├── activity-store.ts          # Persists activity history to JSONL on disk
│   │   ├── menu.ts                    # macOS menu bar and global shortcuts
│   │   ├── util.ts                    # Dev/prod URL resolver (resolveHtmlPath)
│   │   └── services/
│   │       ├── manager.ts             # Spawns and manages Python child processes
│   │       ├── observation-stream.ts  # SSE client that streams observations from sensing
│   │       └── config.json            # Service definitions (ports, commands, env vars)
│   │
│   ├── renderer/                      # React 19 UI
│   │   ├── index.tsx                  # Entry — routes to views based on ?view= query param
│   │   ├── App.tsx                    # Default view: pet avatar + observation bubbles
│   │   └── components/
│   │       ├── OnboardingView.tsx     # First-run setup (mode selection, AI tools, custom prompt)
│   │       ├── SessionChatView.tsx    # Full tutor chat panel
│   │       ├── SessionSetupView.tsx   # Task label + struggle-detection interval picker
│   │       ├── NotificationView.tsx   # Session start/end prompts
│   │       ├── ObservationBubble.tsx  # Tiered status bubbles on the avatar
│   │       ├── PetSprite.tsx          # Animated avatar sprite with mood states
│   │       ├── observation-types.ts   # Shared types, status-to-mood mapping, AI tool catalog
│   │       └── activity-rollup.ts    # Activity panel analytics helpers
│   │
│   └── __tests__/                     # Jest + Testing Library tests
│
├── .erb/                              # Electron React Boilerplate tooling
│   ├── configs/                       # Webpack configs (main, renderer, preload, DLL)
│   └── scripts/                       # Build helpers (Python bundling and service copy)
│
├── assets/                            # App icons and avatar artwork
└── release/
    ├── app/                           # electron-builder app directory (prod entry point)
    └── build/                         # Packaged installers (DMG, NSIS, AppImage)
```

### Multi-window design

A single React bundle is loaded into several `BrowserWindow` instances, each routed by the `?view=` query parameter:

| Window | `?view=` | Purpose |
|---|---|---|
| **Avatar** | _(default)_ | Transparent, always-on-top pet sprite with observation bubbles |
| **Onboarding** | `onboarding` | First-run configuration wizard |
| **Chat** | `session` | Full tutor conversation panel |
| **Session Setup** | `session-setup` | Task label and check-in interval |
| **Notification** | `notification` | Session prompts and system warnings |

### Observation bubbles

The avatar surfaces observations from the screen understanding service in three tiers:

- **Tier 1** (`progress`, `observing`) — informational phrase only, no action needed
- **Tier 2** (`stuck`, `mistake`, `inefficient`, `ai_struggle`, `discernment_opportunity`) — actionable, with a one-click "Help me with this" button
- **Tier 3** (tutor guidance) — full suggestion preview with a link to open the chat panel

Packaged macOS builds use a small AppKit Node-API module. Build with a macOS 26 or later SDK for native Liquid Glass. Earlier SDKs and systems use NSVisualEffectView. The backdrop tracks only the suggestion, leaving the arrow and target clear. Placement reuses a 144 × 84 luminance grid from the current observation and prefers quiet areas away from the target and pointer. No additional screen capture is required.

Passive positioned hints and notification previews close after 20 seconds. Hovering or selecting text pauses the clock and leaves at least 5 seconds to finish reading. Manual previews stay open.

### How the main process orchestrates everything

1. On first launch, collects separate screen understanding and chat provider/model settings;
   credentials are stored in a plaintext configuration file protected with
   owner-only permissions (`chmod 600`) in Electron's user-data directory
2. Checks whether onboarding is complete; if not, opens the onboarding window
3. `ServiceManager` spawns the Python backends (`sensing :8080`, `tutor :8081`)
   with role-specific credentials; development `.env` remains supported
4. An SSE client (`ObservationStream`) connects to `sensing` and forwards observation events to the avatar renderer via IPC
5. The main process precomputes each Tier-2 action and selects one preview surface. A bounded in-memory cache of 64 action fingerprints suppresses repeats for 10 minutes. This does not block explicit requests.
6. Chat messages flow through `sensing/observe` (screen context) → `tutor/events` (guidance) → renderer

### Scripts

| Command | What it does |
|---|---|
| `npm start` | Dev mode — webpack-dev-server on `:1212` + Electron with hot reload |
| `npm run build` | Production webpack build (main + renderer) |
| `npm run build:services` | Bundle both Python executables into one shared `service-dist/coco-services/` runtime |
| `npm run package` | Full production build + electron-builder (DMG / NSIS / AppImage) |
| `npm test` | Run Jest unit tests |

### Package a standalone release from main

Run **Package & Release (standalone)** in GitHub Actions and select `main`.
The workflow rejects other branches and packages the exact commit selected for
that run. Commit the release changes to `main` before starting it.

- **Version:** leave `auto` for `0.2.0` initially, then the next patch after the
  latest stable tag. The committed app version is the minimum, so a future minor
  version bump takes precedence over older tags. An explicit newer stable version
  is also accepted; existing tags cannot be reused.
- **Release notes:** enter the changes users should see on the GitHub release.
- **Platforms:** choose macOS (Apple Silicon), Windows, or all.

These builds require no hosted Coco backend, gateway, router URL, model API key,
or account-service secret. The installer includes the local Python screen understanding,
tutor, personalization, and wake-word runtimes, plus the embedded agent runtime.
Users connect their own model providers or local endpoints after installation.
Builds still download dependencies, and macOS signing contacts Apple.

The workflow installs both npm lockfiles, the locked Python dependencies, and
the Rust toolchain to compile and bundle the `_sensing_native` PyO3 extension
(`lib/sensing/native/`) for each target architecture (`aarch64-apple-darwin`,
`x86_64-pc-windows-msvc`). Before signing, it checks the
embedded agent runtime, runs `tutor-server --dependency-smoke-test`, and runs
`sensing-server --native-smoke-test` to verify the frozen bundle uses the Rust
backend rather than falling back to pure Python. Local `npm run build:python`
also builds `_sensing_native` automatically when `cargo` is installed (set
`COCO_REQUIRE_NATIVE_ACCEL=1` to fail if Rust is unavailable, or
`COCO_SKIP_NATIVE_ACCEL=1` to opt out locally).

#### Automatic tagging & tag-push releases

In addition to manual `workflow_dispatch`, releases can be triggered in two ways:

- **Push a version tag (`vX.Y.Z`)**: pushing a stable semver tag directly runs
  **Package & Release (standalone)** across all platforms and publishes the
  GitHub Release with auto-generated release notes.
- **Bump `desktop/release/app/package.json` on `main`**: the **Auto-Tag &
  Release** workflow (`.github/workflows/auto-tag.yml`) detects when the
  committed version is strictly newer than the latest stable `v*` tag, creates
  `v<version>` idempotently, and invokes `release.yml` via `workflow_call` (so
  the full release runs end-to-end without hitting GitHub's `GITHUB_TOKEN`
  tag-push trigger restriction).

Signed and notarized macOS releases use the GitHub secrets `MAC_CERT`,
`MAC_CERT_PWD`, `APPLE_API_KEY_P8` (base64 encoded), `APPLE_API_KEY_ID`, and
`APPLE_API_ISSUER`. When all 5 secrets are configured, the workflow signs,
notarizes, staples, and verifies (`codesign`/`spctl`/`stapler`) the app before
building installers. When any or all of those secrets are absent, the workflow
emits a warning and signs the bundled services, frameworks, helpers and app
locally before building the installers. A failed verification stops the build.
Ad-hoc signatures provide no Apple developer identity or notarization.
Gatekeeper may still block downloaded copies, and macOS may ask for permissions
again after a rebuild.

To use this fallback locally after building services and the desktop bundles,
run the following from `desktop/`.

```bash
CSC_IDENTITY_AUTO_DISCOVERY=false uv run --no-project npx electron-builder build \
  --publish never --arm64 --dir -c.mac.sign=./scripts/sign-macos-adhoc.cjs \
  -c.mac.notarize=false
```

macOS Apple Silicon builds target `macos-15` and automatically fall back to
`macos-14` if `macos-15` fails to acquire a hosted runner before the job starts.
Signing and notarization checkpoints allow failed jobs to resume within the same
workflow run.

Successful runs publish installers, blockmaps, and stable update metadata to
`Babylonehy/coco-glance`. macOS (Apple Silicon) uses `latest-mac.yml`;
Windows uses `latest.yml`. The assembly step validates every
update file's checksum before publication. Packaged apps check GitHub Releases
for updates. Running the workflow publishes a public release; local
`npm run package` builds installers without publishing.

### Updating Coco Glance on Apple silicon

The local build is named `Coco Glance.app`. It lives next to the
repository directory, at `../../Coco Glance.app` relative to `desktop/`.
Run all commands below from `desktop/` after completing the
[source setup](../README.md#run-from-source).

**First install.** Build the services, create the dedicated signing identity
once and package a candidate. Set a new password in the system dialog.
Use the version from `release/app/package.json`.

```sh
uv run --no-project npm run build:services
uv run --no-project /bin/bash scripts/create-fixed-signer.sh
COCO_FIXED_VERSION=0.2.3 uv run --no-project npm run package:fixed
```

The last line prints the verified candidate path. For a fresh installation,
move `Coco Glance.app` next to the repository.
If there is already a copy there, use the update or migration path below.

**Upgrading from coco Fixed.** Leave the existing `coco Fixed.app` next to the repository. The updater detects that path, checks the original certificate and bundle ID and renames the new copy to `Coco Glance.app`. If both names exist, the updater stops. Keep the original signing keychain.

**Subsequent updates.** Quit the installed app and run the following.

```sh
uv run --no-project npm run update:fixed
```

The command uses the existing `service-dist/coco-services`. If Python services
or Rust extensions changed, rebuild them first with
`uv run --no-project npm run build:services`. To prepare a build without
installing it, run `uv run --no-project npm run package:fixed`. Set
`COCO_FIXED_VERSION` to the new numeric version when changing releases.
Otherwise the installed marketing version stays the same and the build number
advances. Open the installed app again after the update.

New installations use `local.glance.coco.fixed`. Updates read the existing
local bundle identifier and require the same identifier and the same
non-exportable identity named `Coco Fixed Build Signing` in the dedicated
`Coco-Fixed-Signing.keychain-db` keychain. If the keychain is locked, unlock
it in Keychain Access or use the system password dialog with
`uv run --no-project /usr/bin/security unlock-keychain -u "$HOME/Library/Keychains/Coco-Fixed-Signing.keychain-db"`.
Keep this password private. It is separate from the Mac login password.
No upstream update feed is installed. The updater checks both bundles, their
designated requirements, the signing certificate, helpers and service binaries
before switching. A rollback copy is kept under `work/coco-fixed.noindex`
outside the output directory. The original upstream packaging commands use a
different identity and must never be used to replace this app.

**Migrating an existing ad-hoc build.** Keep the old app in place while
creating the identity and building a candidate as above. Quit the old copy.
Do not re-run keychain setup during updates. Inspect the current ad-hoc signature with
`uv run --no-project codesign -d -r- "../../coco Fixed.app"`, then run
`uv run --no-project node scripts/package-fixed.cjs --migrate "$CANDIDATE" "$OLD_CDHASH"`
with the verified candidate path and the current 40-digit hex code hash.
This identity change may require a one-time privacy approval. The workflow
does not change macOS trust or privacy settings. Losing or rotating the
signing key requires an explicit migration. It is for local use on this Mac
and does not provide Developer ID notarization.

### Signed macOS releases

Local `npm run package` enforces signing (`forceCodeSigning: true` in
`package.json`) and requires a valid `Developer ID Application` identity
(GitHub Actions uses ad-hoc signing when credentials are incomplete). On a local build
Mac, install the certificate and its private key in the login keychain, then
verify it with:

```bash
security find-identity -v -p codesigning
```

For notarization, create an Apple app-specific password and provide the
credentials only in the packaging shell or CI secret store:

```bash
export APPLE_ID="your-apple-account@example.com"
export APPLE_APP_SPECIFIC_PASSWORD="xxxx-xxxx-xxxx-xxxx"
export APPLE_TEAM_ID="TXPTCX3TMU"

npm run package
```

Electron-builder automatically selects the installed `Developer ID
Application` identity. If a build Mac has multiple matching identities, set
`CSC_NAME` to a qualifier such as `Yijia Shao (TXPTCX3TMU)`; do not include the
`Developer ID Application:` prefix.

Do not put the certificate, private key, or notarization credentials in the
repository or application `.env`. Electron-builder signs with Hardened Runtime,
submits the app through Apple notary service, and staples the accepted ticket.
After packaging, verify each generated `.app` with:

```bash
codesign --verify --deep --strict --verbose=2 "release/build/mac-arm64/Coco Glance.app"
spctl --assess --verbose --type exec "release/build/mac-arm64/Coco Glance.app"
xcrun stapler validate "release/build/mac-arm64/Coco Glance.app"
```

The output directory can be `release/build/mac` for an x64 build.

To test the first-launch flow without changing your normal profile, point the
development app at a fresh directory:

```bash
export COCO_TEST_DATA="$(mktemp -d /tmp/coco-model-test.XXXXXX)"
COCO_DESKTOP_USER_DATA_DIR="$COCO_TEST_DATA" npm start
```

### Dependency compatibility checks

Coco bundles its own Pi SDK; updating a global `pi` command does not update Coco.
The agent packages are pinned in `release/app/package.json` and
`release/app/package-lock.json`. Use npm for this directory; its old empty pnpm
lockfile has been removed. `release/app/.npmrc` preserves exact versions on install.
The SDK and server have independent release versions and need not match.

Dependabot checks the Pi packages and bundled extensions weekly and groups their
updates into a pull request. Once `.github/dependabot.yml` reaches the default
branch, GitHub starts these checks. Updates remain reviewable PRs; they are not
merged or shipped automatically.

The **Pi compatibility** CI jobs run on Linux, macOS and Windows for pull requests,
main/dev pushes and manual runs. They install both npm lockfiles, run all agent
runtime tests (including inference and thinking), type-check, build the desktop
app and run the host permission/UI tests. No model credentials are needed.
Review upstream breaking changes along with these checks before merging a Pi
update; ship the tested versions in a normal Coco release.

For a manual upgrade, from `desktop`:

```bash
npm --prefix release/app install --save-exact --ignore-scripts @earendil-works/pi-coding-agent@<sdk-version> @earendil-works/pi-server@<server-version>
npm run test:agent
npm run typecheck
npm run build
npm run test:agent-host
```


`uv.lock` pins the Python dependency versions used by development, CI, and
release builds. CI runs `uv sync --locked`; changing a dependency requires
regenerating and committing the lockfile with the manifest change. To upgrade
one dependency, run `uv lock --upgrade-package <package>` and review the diff.

The Dependency compatibility workflow tests Python 3.12 on Apple Silicon,
Intel macOS, and Windows. It checks installed requirements and sends real
synchronous and asynchronous LiteLLM tool calls to a local HTTP server. It needs
no provider credentials and does not call a real model. Run it locally with:

```bash
uv run --locked python -m external_api.dependency_smoke
```

Release builds repeat this check before packaging, then run
`tutor-server --dependency-smoke-test` from the frozen services bundle before
signing. A failure stops the release before installers are published.

### Native Pi provider login

In **Settings → Models & providers → Agent connection** (also available during
onboarding), choose a Pi provider and sign in with its OAuth button or enter an API
key. Complete the browser/device-code flow or paste the callback when prompted,
choose a model, then click **Use native Pi**. **Use Coco bridge** switches back to
the existing local Python model configuration.

Pi owns provider authentication and token refresh. Credentials are stored in the
SDK's `pi/auth.json` under Electron's user-data directory; they are not sent to the
renderer or to a hosted Coco backend. This is a local credential file, not an OS
keychain. The connection selection is stored separately in `pi-connection.json`.
Sign out removes the selected provider's stored Pi credentials (environment-provided
credentials, if any, are managed outside the app).

Native text/image chat and Pi's file/command tools do not require Python services.
When the local Coco service is running, its context and tools remain available.
Screen understanding, proactive suggestions, and voice transcription still require the
local services and their model configuration. Native login alone does not configure
those services. Native-only users can finish onboarding after choosing a Pi model.

### Remembered workspace and file access

Coco requests workspace access only when a file tool first needs it. Greetings
and ordinary conversation do not prompt for file access. Commands and outside-file
requests use their own approvals without a redundant workspace prompt.

Allowing a workspace saves its read/edit grant across chats and app restarts.
Changing folders or rebuilding a chat runtime does not revoke previously approved
workspaces. The first approval after upgrading establishes the saved grant;
permissions are not inferred from old chat messages.

When a file tool needs a path outside the workspace, Coco shows the resolved path
and requested read or read/edit scope. **Allow once** resumes that tool invocation.
**Always allow in this workspace** saves access to that file, or the requested
folder and its contents, for future chats using the same workspace. Read-only
permissions do not authorize writes. A grant for one file does not cover siblings.

Open **Workspace access** beside the folder selector to revoke workspace access,
additional file grants, or saved command approvals. Revoking workspace access
also stops runtimes using that workspace. Revoking an individual file/command rule
restores prompts for future calls; an operation already running may finish.
Grants are scoped to canonical workspace paths and stored in Electron's user-data
directory. Shell commands retain their separate approval flow.
