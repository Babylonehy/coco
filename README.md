<p align="center" style="text-align: center;">
  <img src="assets/github-logo.svg" alt="Coco" width="360">
</p>

<h3 align="center" style="text-align: center;">
Proactive agent that grows with you
</h3>
<p align="center" style="text-align: center;">
| <a href="https://nvlabs.github.io/deep-personalization/"><b>Blog</b></a> | <a href="https://arxiv.org/abs/2611.13457"><b>Paper</b></a> | <a href="https://github.com/mit-han-lab/cti-engine"><b>On-device Engine</b></a> | <a href="https://huggingface.co/collaborative-agents"><b>Data</b></a> |
</p>

---

Coco is a desktop agent that observes your computer-use context and offers help when you need it. It spots repetitive work, brings together context across apps, and suggests useful next steps without waiting for a prompt.

Coco uses a **dual-agent architecture**:

- **Always-on Observer Agent** follows your activity across apps, builds context, and identifies when help would be useful.
- **Execution Agent**, built on [pi](https://github.com/earendil-works/pi), turns that context into action, with **computer-use and browser-use support**.

**Deploy local models with one command** using [CTI-engine](https://github.com/mit-han-lab/cti-engine) on **RTX 5090, RTX PRO 6000, and DGX Spark**, running Linux with **NVIDIA driver 580 or newer** and the **NVIDIA Container Toolkit**. See the [personalization and local deployment guide](lib/personalization/README.md) for commands and configuration.

### You can Use Coco to

- **Get help in the moment:** receive proactive suggestions when you're stuck, summarize what you're working on, and automate repetitive tasks.
- **Build a local personal agent:** turn local compute into an AI agent that can grows with you
- **Study proactive assistance:** export standardized training and activity data and derive workflows from daily usage

## Architecture & Performance

Recent architectural upgrades overhaul Coco's sensing pipeline, runtime responsiveness, desktop UX, data portability, and release automation:

### Rust Native Sensing Hot Path & Performance
- **GIL-free Rust acceleration (`_sensing_native`)**: High-frequency frame diffing (64×36 integer BT.601 grayscale grid), normalized region masking, and BGRA/RGB-to-JPEG encoding are offloaded from Python/Pillow to a Rust PyO3 extension in [`lib/sensing/native/`](lib/sensing/native/) that releases the Python GIL (`py.allow_threads`). When the native wheel is not installed, [`lib/sensing/sensing/native_accel.py`](lib/sensing/sensing/native_accel.py) transparently falls back to a pure-Python/NumPy/Pillow implementation with matching semantics.
- **Non-blocking async pipeline**: Background image segmentation and database/processing work run off the event loop via `asyncio.to_thread` (`lib/sensing/sensing/streamer.py`).
- **O(1) typing-burst JPEG flush & event state machine**: [`SensingStateMachine`](lib/sensing/sensing/event_state.py) decouples OS input callbacks from disk I/O by holding only the latest raw frame in memory during a typing burst, encoding `_first.jpg` and `_final.jpg` once per burst rather than re-encoding on every keystroke.
- **True sleep/pause & app exclusions**: Explicit Sleep/manual pause is tracked independently from automatic idle and display-sleep pause so stray input never accidentally wakes an explicitly paused session. Capture, diffing, and indexing also skip configurable excluded apps, bundle IDs, and window titles (`lib/sensing/sensing/exclusions.py`).

### Configurable Timing Intervals
- Sensing capture, input debounce, and inactivity/sleep intervals (such as capture frame interval, observer/streamer intervals, display topology polling, screen history sampling, click/scroll debounce, keyboard session timeout, and inactivity/sleep timeouts) are validated and live-reloadable via backend APIs and the desktop **Settings → General** UI.
- Configuration is defined in [`lib/sensing/sensing/timing_config.py`](lib/sensing/sensing/timing_config.py), persisted atomically to JSON, and shared across services via `COCO_TIMING_CONFIG_PATH`.

### Standardized Data Export & Import (`schema_version: 2`)
- Formal JSON Schema (Draft 2020-12) validated backup and restore via `GET /data/export`, `POST /data/import`, and `GET /data/export/schema` (`coco.backend-export.v2` in [`data_transfer.py`](lib/proactive_tutor/proactive_tutor/data_transfer.py) and [`data_transfer_schema.py`](lib/proactive_tutor/proactive_tutor/data_transfer_schema.py)).
- Covers all 8 persisted backend sections: `settings`, `conversations`, `memory`, `session_records`, `personalization`, `sensing`, `screen_history`, and `runtime_data`.
- Includes an integrity manifest with entity counts and per-section/bundle SHA-256 checksums, strict exclusion of credential files with default secret redaction, `merge` (default) and `overwrite` conflict modes plus `dry_run` preview, and full `schema_version: 1` backwards compatibility.

### Transparent Desktop Suggestion Overlay
- Proactive suggestions render in a non-focus-stealing, click-through-safe transparent Electron overlay window ([`suggestion-overlay.ts`](desktop/src/main/suggestion-overlay.ts), [`SuggestionOverlayView.tsx`](desktop/src/renderer/components/SuggestionOverlayView.tsx)) with multi-display and HiDPI coordinate mapping.
- Displays SVG target highlights and connector lines to the relevant on-screen region, with one-click direct copy and thumbs up/down feedback ratings.

### Native Extension Packaging & Release Automation
- Cross-platform `_sensing_native` wheels are compiled via `maturin` for `aarch64-apple-darwin`, `x86_64-apple-darwin`, and `x86_64-pc-windows-msvc` and bundled into the shared PyInstaller runtime ([`build-python.js`](desktop/.erb/scripts/build-python.js), [`.github/workflows/release.yml`](.github/workflows/release.yml)).
- Release builds enforce native bundling with `COCO_REQUIRE_NATIVE_ACCEL=1` and run pre-signing `sensing-server --native-smoke-test` (alongside `tutor-server --dependency-smoke-test`) before packaging. Automated tagging and release workflows (`.github/workflows/auto-tag.yml`, `.github/workflows/release.yml`) publish signed updates on version bumps or `vX.Y.Z` tags.

## Quickstart

Download and install the latest [release version](https://github.com/collaborative-agents/coco/releases/latest) to use Coco directly. We support **macOS (Apple Silicon)**, **macOS (Intel)**, and **Windows**.

To run from source, install [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org/), then run:

```bash
# 1. Clone
git clone https://github.com/collaborative-agents/coco.git
cd coco

# 2. Install packages for the Python services
uv sync

# (Optional) Build and install the Rust native sensing accelerator (_sensing_native)
# Requires Rust/Cargo; without it, Coco automatically uses the pure-Python fallback.
uv pip install --no-deps --force-reinstall lib/sensing/native

# 3. Launch the desktop app
cd desktop
npm install
npm start
```

When packaging Python services locally (`npm run build:python` in `desktop/`), `_sensing_native` is built automatically if `cargo` is installed. Set `COCO_REQUIRE_NATIVE_ACCEL=1` to fail if Rust is unavailable, or `COCO_SKIP_NATIVE_ACCEL=1` to opt out locally.

Choose your model provider in onboarding or Settings. Coco supports local and hosted models.

## Three ways to “Ask Coco”

Besides receiving proactive support, you can ask Coco for help at any time:

1. **Click the avatar or toolbar button** to open Coco and type your question.
2. **Press Command + Shift + Space** to open Coco and attach a screenshot as visual context.
3. **Say “Hey Coco”** for the lowest-friction, voice-first entry point. Voice activation must first be enabled in Settings.

You can ask for help through text, voice, or visual context and get assistance instantly.

## Documentation

- [Desktop app and development](desktop/README.md)
- [Personalization and local deployment](lib/personalization/README.md)

## Privacy

Coco runs locally and has no telemetry or analytics. Settings and activity history stay on your machine. Screen understanding sends screenshots to your selected model provider; use a local model to keep that processing on your hardware. See [PRIVACY.md](PRIVACY.md) for details.


## Acknowledgments

Thanks to Long Lin for the avatar design. Coco is built upon [GUM](https://github.com/GeneralUserModels/gum) and [pi](https://github.com/earendil-works/pi).


## License

[Apache License 2.0](LICENSE).

## Citation

If you use Coco in your research, please cite:

```bibtex
@article{shao2026deep,
  title={Deep Personalization: Continuous Context Observation for Local Proactive Agents},
  author={Shao, Yijia and Bian, Song and Guo, Junxian and Jiang, Jindong and Dong, Zhen and Mao, Huizi and Yang, Diyi and Han, Song},
  journal={arXiv preprint arXiv:2611.13457},
  year={2026}
}

@software{coco2026,
  title        = {Coco: Proactive Co-Assistant Through Continuous Context Observation},
  author       = {Shao, Yijia and Wang, Yihan, Wang, Haowen, and Yang, Diyi},
  year         = {2026},
  url          = {https://github.com/collaborative-agents/coco},
  note         = {Proactive co-assistant that senses computer-use context and offers timely help, running fully on-device.}
}
```
